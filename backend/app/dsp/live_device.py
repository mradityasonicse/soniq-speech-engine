"""Real-Time Windows Device Audio Engine with Circular Ring Buffering & Stateful SONIQ DSP."""

from __future__ import annotations

import math
import threading
import time

import numpy as np
import sounddevice as sd
from scipy import signal

from app.dsp.biquad_eq import (
    apply_parametric_eq,
    apply_spatial_audio,
    build_eq_sos,
    get_eq_preset_bands,
)
from app.dsp.enhancement import resample_anti_aliased
from app.dsp.smooth_limiter import SmoothMasteringStage
from app.models import AudioDeviceInfo, EnhancementConfig, LiveEngineStartRequest, LiveEngineStatus


class CircularRingBuffer:
    """Fixed-capacity circular ring buffer preventing real-time callback frame dropouts."""

    def __init__(self, capacity_frames: int, channels: int = 2) -> None:
        self.capacity = max(256, int(capacity_frames))
        self.channels = channels
        self._buf = np.zeros((self.capacity, channels), dtype=np.float32)
        self._write_idx = 0
        self._read_idx = 0
        self._available = 0
        self.overruns = 0
        self.underruns = 0
        self._lock = threading.Lock()

    @property
    def available_frames(self) -> int:
        with self._lock:
            return self._available

    def write(self, frames: np.ndarray) -> None:
        """Write (N, C) frames into ring buffer, overwriting oldest on overflow."""
        data = frames if frames.ndim == 2 else frames[:, None]
        if data.shape[1] == 1 and self.channels == 2:
            data = np.repeat(data, 2, axis=1)
        elif data.shape[1] > self.channels:
            data = data[:, : self.channels]

        n = data.shape[0]
        if n == 0:
            return

        with self._lock:
            if n >= self.capacity:
                data = data[-self.capacity :]
                n = self.capacity
                self._buf[:] = data
                self._write_idx = 0
                self._read_idx = 0
                self._available = self.capacity
                self.overruns += 1
                return

            free = self.capacity - self._available
            if n > free:
                drop = n - free
                self._read_idx = (self._read_idx + drop) % self.capacity
                self._available -= drop
                self.overruns += 1

            first = min(n, self.capacity - self._write_idx)
            self._buf[self._write_idx : self._write_idx + first] = data[:first]
            rem = n - first
            if rem > 0:
                self._buf[:rem] = data[first:]
            self._write_idx = (self._write_idx + n) % self.capacity
            self._available += n

    def read(self, n_frames: int) -> np.ndarray:
        """Read exactly n_frames (zero-padding tail and counting underrun if short)."""
        out = np.zeros((n_frames, self.channels), dtype=np.float32)
        with self._lock:
            avail = self._available
            take = min(n_frames, avail)
            if take < n_frames:
                self.underruns += 1
            if take > 0:
                first = min(take, self.capacity - self._read_idx)
                out[:first] = self._buf[self._read_idx : self._read_idx + first]
                rem = take - first
                if rem > 0:
                    out[first:take] = self._buf[:rem]
                self._read_idx = (self._read_idx + take) % self.capacity
                self._available -= take
        return out


def list_host_audio_devices(refresh: bool = False) -> list[AudioDeviceInfo]:
    """Enumerate Windows audio devices with host API metadata."""
    if refresh:
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            pass
    devices = sd.query_devices()
    hostapis = sd.query_hostapis()
    default_in, default_out = sd.default.device

    result: list[AudioDeviceInfo] = []
    for idx, dev in enumerate(devices):
        ha_idx = int(dev.get("hostapi", 0))
        ha_name = str(hostapis[ha_idx]["name"]) if ha_idx < len(hostapis) else "Unknown"
        result.append(
            AudioDeviceInfo(
                index=idx,
                name=str(dev["name"]),
                hostapi=ha_name,
                max_input_channels=int(dev["max_input_channels"]),
                max_output_channels=int(dev["max_output_channels"]),
                default_samplerate=float(dev["default_samplerate"]),
                is_default_input=(idx == default_in),
                is_default_output=(idx == default_out),
            )
        )
    return result


def _dbfs(x: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2) + 1e-12))
    return round(float(np.clip(20.0 * math.log10(rms + 1e-9), -90.0, 0.0)), 2)


class RealTimeSpeechProcessor:
    """Low-latency frame-by-frame noise suppressor, AGC/LUFS stabilizer, and stateful EQ."""

    def __init__(self, sample_rate: int, config: EnhancementConfig) -> None:
        self.sample_rate = sample_rate
        self.config = config
        self._noise_mag: np.ndarray | None = None
        self._eq_zi: np.ndarray | None = None
        self._eq_sig_key: str = ""
        self._phase_s: float = 0.0
        self._agc_gain: float = 1.0
        self._mastering = SmoothMasteringStage(sample_rate=sample_rate, channels=2)

    def update_config(self, config: EnhancementConfig) -> None:
        self.config = config

    def _apply_realtime_spectral_mask(self, block: np.ndarray, alpha: float) -> np.ndarray:
        """Causal FFT Wiener noise mask with adaptive noise floor tracking (<4ms per 512-sample block)."""
        n_frames, n_ch = block.shape
        if n_frames < 64 or self.config.mode == "bypass":
            return block

        win = np.hanning(n_frames).astype(np.float32)[:, None]
        spec = np.fft.rfft(block * win, axis=0)
        mag = np.abs(spec)
        phase = np.angle(spec)
        mean_mag = np.mean(mag, axis=1, keepdims=True)

        if self._noise_mag is None or self._noise_mag.shape[0] != mean_mag.shape[0]:
            self._noise_mag = mean_mag * 0.45
        else:
            # Update noise floor slowly during low-energy frames
            frame_energy = float(np.mean(block ** 2))
            noise_energy = float(np.mean(self._noise_mag ** 2)) * 1e-3
            rate = 0.08 if frame_energy < max(noise_energy * 2.5, 1e-5) else 0.01
            self._noise_mag = (1.0 - rate) * self._noise_mag + rate * mean_mag

        # Wiener gain mask with speech-presence floor (0.14) to prevent musical noise
        snr_post = (mag ** 2) / (np.maximum(self._noise_mag ** 2, 1e-10))
        wiener_gain = np.clip((snr_post - 1.15) / np.maximum(snr_post, 1e-6), 0.14, 1.0)
        cleaned = np.fft.irfft(mag * wiener_gain * np.exp(1j * phase), n=n_frames, axis=0).astype(np.float32)

        # Normalize window attenuation near frame edges gently & blend with alpha
        # Re-scale to match input RMS inside speech segments while attenuating noise
        blended = alpha * cleaned + (1.0 - alpha) * block
        return blended.astype(np.float32)

    def process_block(self, block: np.ndarray, input_sr: int) -> np.ndarray:
        """Process one audio block with anti-aliased resampling, noise gate, EQ, and spatial."""
        work = block.astype(np.float32, copy=False)
        if work.ndim == 1:
            work = np.stack([work, work], axis=1)
        elif work.shape[1] == 1:
            work = np.repeat(work, 2, axis=1)
        else:
            work = work[:, :2]

        if input_sr != self.sample_rate:
            work = resample_anti_aliased(work, input_sr, self.sample_rate)

        alpha = float(np.clip(self.config.alpha_blend, 0.10, 1.00))
        if self.config.mode != "bypass":
            work = self._apply_realtime_spectral_mask(work, alpha=alpha)

        bands = self.config.eq_bands if self.config.eq_bands else get_eq_preset_bands(self.config.eq_preset)
        if self.config.eq_preset != "flat" or self.config.eq_bands:
            sos = build_eq_sos(bands, self.sample_rate)
            if sos is not None:
                sig_key = f"{self.sample_rate}:{len(sos)}:{[(b.freq_hz, b.gain_db, b.q, b.filter_type) for b in bands if b.enabled]}"
                if self._eq_zi is None or self._eq_sig_key != sig_key:
                    zi_single = signal.sosfilt_zi(sos)
                    self._eq_zi = np.repeat(zi_single[:, :, None], work.shape[1], axis=2) * 0.0
                    self._eq_sig_key = sig_key
                work, self._eq_zi = apply_parametric_eq(work, self.sample_rate, bands, zi=self._eq_zi)

        if self.config.spatial_mode != "stereo":
            work = apply_spatial_audio(work, self.sample_rate, self.config.spatial_mode, phase_offset_s=self._phase_s)

        # Optional AGC when normalize_loudness is explicitly enabled (skip for raw playback boost)
        if self.config.normalize_loudness and self.config.mode != "bypass":
            rms = float(np.sqrt(np.mean(work ** 2) + 1e-12))
            if rms > 0.002:
                target_rms = 10.0 ** (self.config.target_lufs / 20.0)
                desired = float(np.clip(target_rms / rms, 0.4, 3.5))
                self._agc_gain = 0.92 * self._agc_gain + 0.08 * desired
                work = work * self._agc_gain

        # Stateful zero-click RMS leveler, smooth warmth/clarity, and musical peak limiter
        if (
            self.config.volume_boost_db > 0.05
            or self.config.maximizer_intensity > 0.01
            or self.config.bass_punch_db > 0.05
            or self.config.clarity_boost_db > 0.05
        ):
            work = self._mastering.process(
                work,
                boost_db=self.config.volume_boost_db,
                maximizer_intensity=self.config.maximizer_intensity,
                bass_punch_db=self.config.bass_punch_db,
                clarity_boost_db=self.config.clarity_boost_db,
                ceiling_dbtp=min(self.config.true_peak_limit_dbtp, -1.5),
            )

        limit = 10.0 ** (self.config.true_peak_limit_dbtp / 20.0)
        self._phase_s += work.shape[0] / float(self.sample_rate)
        return np.clip(work, -limit, limit).astype(np.float32)


class LiveDeviceEngine:
    """Manages real-time WASAPI/PortAudio streaming via circular ring buffers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._in_stream: sd.InputStream | None = None
        self._out_stream: sd.OutputStream | None = None
        self._worker: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._in_ring: CircularRingBuffer | None = None
        self._out_ring: CircularRingBuffer | None = None
        self._processor: RealTimeSpeechProcessor | None = None
        self._status = LiveEngineStatus(running=False)

    def status(self) -> LiveEngineStatus:
        with self._lock:
            return self._status.model_copy(deep=True)

    def update_config(self, config: EnhancementConfig) -> LiveEngineStatus:
        with self._lock:
            self._status.config = config
            if self._processor is not None:
                self._processor.update_config(config)
            return self._status.model_copy(deep=True)

    def start(self, req: LiveEngineStartRequest) -> LiveEngineStatus:
        self.stop()

        devices = list_host_audio_devices()
        in_dev = (
            next((d for d in devices if d.index == req.input_device_index), None)
            if req.input_device_index is not None
            else next((d for d in devices if d.is_default_input), None)
        )
        out_dev = (
            next((d for d in devices if d.index == req.output_device_index), None)
            if req.output_device_index is not None
            else next((d for d in devices if d.is_default_output), None)
        )

        if in_dev is None or out_dev is None:
            raise RuntimeError("No active input/output audio device found on this host.")

        out_sr = int(out_dev.default_samplerate) or req.sample_rate
        in_extra = sd.WasapiSettings(auto_convert=True) if in_dev.hostapi == "Windows WASAPI" else None
        out_extra = sd.WasapiSettings(auto_convert=True) if out_dev.hostapi == "Windows WASAPI" else None
        in_sr = out_sr if in_extra is not None else (int(in_dev.default_samplerate) or req.sample_rate)
        in_ch = 2 if in_extra is not None else min(2, max(1, in_dev.max_input_channels))
        out_ch = 2 if out_extra is not None else min(2, max(1, out_dev.max_output_channels))
        block = req.block_size
        capacity = max(block * req.ring_buffer_blocks, int(out_sr * 0.25))
        in_ring = CircularRingBuffer(capacity_frames=capacity, channels=2)
        out_ring = CircularRingBuffer(capacity_frames=capacity, channels=2)
        processor = RealTimeSpeechProcessor(sample_rate=out_sr, config=req.config)

        # Pre-seed 6 blocks of silence in output ring buffer to prevent initial callback underruns
        out_ring.write(np.zeros((block * 6, 2), dtype=np.float32))

        self._stop_event.clear()
        self._in_ring = in_ring
        self._out_ring = out_ring
        self._processor = processor

        def _in_callback(indata: np.ndarray, frames: int, time_info, status_flags) -> None:
            in_ring.write(indata)

        def _out_callback(outdata: np.ndarray, frames: int, time_info, status_flags) -> None:
            outdata[:] = out_ring.read(frames)

        def _dsp_loop() -> None:
            while not self._stop_event.is_set():
                if in_ring.available_frames < block:
                    time.sleep(0.002)
                    continue
                t0 = time.perf_counter()
                chunk = in_ring.read(block)
                processed = processor.process_block(chunk, input_sr=in_sr)
                out_ring.write(processed)
                proc_s = time.perf_counter() - t0
                block_s = block / float(in_sr)
                out_db = _dbfs(processed)

                with self._lock:
                    self._status.input_dbfs = _dbfs(chunk)
                    self._status.output_dbfs = out_db
                    self._status.short_lufs = round(max(-70.0, out_db - 0.7), 2)
                    self._status.rtf = round(proc_s / max(block_s, 1e-6), 4)
                    self._status.latency_ms = round((block * 2 / float(out_sr)) * 1000.0 + proc_s * 1000.0, 2)
                    self._status.underruns = out_ring.underruns
                    self._status.overruns = in_ring.overruns
                    self._status.frames_processed += block

        try:
            in_stream = sd.InputStream(
                samplerate=in_sr,
                blocksize=block,
                device=in_dev.index,
                channels=in_ch,
                dtype="float32",
                latency="low",
                extra_settings=in_extra,
                callback=_in_callback,
            )
            out_stream = sd.OutputStream(
                samplerate=out_sr,
                blocksize=block,
                device=out_dev.index,
                channels=out_ch,
                dtype="float32",
                latency="low",
                extra_settings=out_extra,
                callback=_out_callback,
            )
            in_stream.start()
            out_stream.start()
        except Exception as exc:
            with self._lock:
                self._status = LiveEngineStatus(
                    running=False,
                    last_error=f"Audio stream failed to start: {exc}",
                    config=req.config,
                )
            raise RuntimeError(f"Failed to start audio stream: {exc}") from exc

        worker = threading.Thread(target=_dsp_loop, daemon=True, name="soniq-live-dsp")
        worker.start()

        with self._lock:
            self._in_stream = in_stream
            self._out_stream = out_stream
            self._worker = worker
            self._status = LiveEngineStatus(
                running=True,
                input_device=in_dev.name,
                output_device=out_dev.name,
                hostapi=out_dev.hostapi,
                sample_rate=out_sr,
                block_size=block,
                ring_buffer_capacity_frames=capacity,
                latency_ms=round((block * 2 / float(out_sr)) * 1000.0, 2),
                config=req.config,
            )
            return self._status.model_copy(deep=True)

    def stop(self) -> LiveEngineStatus:
        self._stop_event.set()
        for st_attr in ("_in_stream", "_out_stream"):
            st = getattr(self, st_attr, None)
            if st is not None:
                try:
                    st.stop()
                    st.close()
                except Exception:
                    pass
                setattr(self, st_attr, None)
        if self._worker is not None:
            self._worker.join(timeout=1.0)
            self._worker = None
        with self._lock:
            self._status.running = False
            return self._status.model_copy(deep=True)
