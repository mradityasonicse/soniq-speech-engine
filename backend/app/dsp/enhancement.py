"""Diagnostic Acoustic Audit, Non-Generative Neural Mask (80% blend), Dereverb/BWE, and LUFS Normalization."""

from __future__ import annotations

import math

import noisereduce as nr
import numpy as np
import pyloudnorm as pyln
from scipy import signal

from app.models import AcousticAuditResult, DefectClass


def to_mono(audio: np.ndarray) -> np.ndarray:
    """Convert (N,) or (N, C) audio to float32 mono."""
    if audio.ndim == 1:
        return audio.astype(np.float32, copy=False)
    return np.mean(audio, axis=1, dtype=np.float32)


def resample_anti_aliased(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Polyphase anti-aliasing resampler preventing sample-rate mismatch folding."""
    if src_sr == dst_sr or audio.size == 0:
        return audio.astype(np.float32, copy=False)
    g = math.gcd(int(src_sr), int(dst_sr))
    up = int(dst_sr) // g
    down = int(src_sr) // g
    axis = 0
    return signal.resample_poly(audio.astype(np.float64, copy=False), up, down, axis=axis).astype(np.float32)


def measure_loudness_and_peak(audio: np.ndarray, sample_rate: int) -> tuple[float, float]:
    """Measure ITU-R BS.1770-4 integrated LUFS and 4x oversampled true peak (dBTP)."""
    x = audio.astype(np.float64, copy=False)
    if x.size == 0:
        return -70.0, -90.0

    # Ensure minimum 0.4s length for BS.1770 gating block
    min_samples = int(0.45 * sample_rate)
    if x.shape[0] < min_samples:
        pad = min_samples - x.shape[0]
        x_lufs = np.pad(x, ((0, pad), (0, 0)) if x.ndim > 1 else (0, pad))
    else:
        x_lufs = x

    meter = pyln.Meter(sample_rate)
    try:
        lufs = float(meter.integrated_loudness(x_lufs))
    except Exception:
        lufs = -70.0
    if not math.isfinite(lufs):
        lufs = -70.0

    # 4x oversampled true peak
    upsampled = signal.resample_poly(x, 4, 1, axis=0)
    peak = float(np.max(np.abs(upsampled))) if upsampled.size else 0.0
    true_peak_dbtp = 20.0 * math.log10(max(peak, 1e-6))
    return round(lufs, 2), round(true_peak_dbtp, 2)


def measure_bandwidth_cutoff_khz(audio: np.ndarray, sample_rate: int) -> float:
    """Measure active-speech -50 dB power-spectral-density roll-off cutoff in kHz."""
    mono = to_mono(audio)
    if mono.size < 512:
        return round((sample_rate * 0.5) / 1000.0, 2)

    frame_len = max(512, min(2048, int(0.032 * sample_rate)))
    hop = frame_len // 2
    n_frames = max(1, (mono.size - frame_len) // hop + 1)
    frames = np.stack(
        [mono[i * hop : i * hop + frame_len] for i in range(n_frames)],
        axis=0,
    ).astype(np.float64)
    energies = np.mean(frames ** 2, axis=1)
    thresh = max(float(np.percentile(energies, 70)) * 0.1, 1e-9)
    active_frames = frames[energies >= thresh]
    if active_frames.shape[0] == 0:
        active_frames = frames

    # Hann-window each active frame before FFT so frame boundaries never cause spectral leakage
    win = np.hanning(frame_len)[None, :]
    spec = np.fft.rfft(active_frames * win, axis=1)
    psd = np.mean(np.abs(spec) ** 2, axis=0)
    freqs = np.fft.rfftfreq(frame_len, d=1.0 / float(sample_rate))
    psd_db = 10.0 * np.log10(np.maximum(psd, 1e-18))

    speech_band = (freqs >= 200.0) & (freqs <= min(4000.0, sample_rate * 0.45))
    peak_db = float(np.max(psd_db[speech_band])) if np.any(speech_band) else float(np.max(psd_db))
    cutoff_mask = (freqs >= 300.0) & (psd_db >= (peak_db - 50.0))
    if not np.any(cutoff_mask):
        return 0.3
    cutoff_hz = float(np.max(freqs[cutoff_mask]))
    return round(cutoff_hz / 1000.0, 2)


def estimate_snr_and_rt60(audio: np.ndarray, sample_rate: int) -> tuple[float, float]:
    """Estimate active speech SNR (dB) and room reverberation decay RT60 (seconds)."""
    mono = to_mono(audio)
    frame_len = max(160, int(0.020 * sample_rate))
    n_frames = mono.size // frame_len
    if n_frames < 4:
        return 25.0, 0.15

    frames = mono[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    noise_floor = float(np.percentile(rms, 10))
    speech_level = float(np.percentile(rms, 90))
    snr_db = 20.0 * math.log10(max(speech_level, 1e-6) / max(noise_floor, 1e-6))
    snr_db = float(np.clip(snr_db, -5.0, 60.0))

    # Estimate RT60 from active decay segments strictly above the stationary noise floor
    env_db = 20.0 * np.log10(rms + 1e-9)
    noise_db = 20.0 * math.log10(max(noise_floor, 1e-6))
    frame_dt = frame_len / float(sample_rate)
    decay_rates: list[float] = []
    peak_thresh = float(np.percentile(env_db, 75))
    for i in range(1, n_frames - 4):
        if env_db[i] >= peak_thresh and env_db[i] >= env_db[i - 1]:
            max_steps = min(n_frames - i, int(0.80 / frame_dt))
            drop = 0.0
            steps = 0
            for k in range(1, max_steps):
                # Stop once decay hits the noise floor or stops dropping monotonically
                if env_db[i + k] <= noise_db + 3.0:
                    break
                if env_db[i + k] <= env_db[i + k - 1] - 0.12:
                    drop = env_db[i] - env_db[i + k]
                    steps = k
                elif env_db[i + k] <= env_db[i + k - 1] + 0.5 and drop < 12.0:
                    steps = k
                else:
                    break
            if steps >= 4 and drop >= 6.0:
                rt60 = (60.0 / drop) * (steps * frame_dt)
                if 0.08 <= rt60 <= 2.5:
                    decay_rates.append(rt60)

    # Also inspect silent-gap spectral flatness: additive noise has flat broadband floor (>0.35),
    # while reverberation decays preserve tonal/vocal spectral structure (<0.25).
    low_indices = np.argsort(rms)[: max(2, n_frames // 6)]
    low_frames = frames[low_indices]
    mag = np.abs(np.fft.rfft(low_frames, axis=1)) + 1e-12
    geom_mean = np.exp(np.mean(np.log(mag), axis=1))
    arith_mean = np.mean(mag, axis=1)
    flatness = float(np.median(geom_mean / np.maximum(arith_mean, 1e-12)))

    rt60_est = float(np.median(decay_rates)) if decay_rates else 0.18
    if flatness > 0.30 and rt60_est > 0.35:
        # Broadband additive noise floor inflating apparent tail duration
        rt60_est = min(rt60_est, 0.25)

    return round(snr_db, 2), round(rt60_est, 2)


def audit_signal(
    audio: np.ndarray,
    sample_rate: int,
    has_video: bool = False,
    video_codec: str | None = None,
) -> AcousticAuditResult:
    """Run Step 1 Diagnostic Acoustic Audit and select optimal enhancement paradigm."""
    channels = 1 if audio.ndim == 1 else int(audio.shape[1])
    duration_s = round(audio.shape[0] / float(sample_rate), 3) if sample_rate else 0.0
    snr_db, rt60_s = estimate_snr_and_rt60(audio, sample_rate)
    bw_khz = measure_bandwidth_cutoff_khz(audio, sample_rate)
    lufs, true_peak = measure_loudness_and_peak(audio, sample_rate)

    warnings: list[str] = []
    if sample_rate < 44100:
        warnings.append(
            f"Input sample rate is {sample_rate} Hz; anti-aliased resampling to 48 kHz recommended."
        )
    if true_peak > -0.3:
        warnings.append(f"Near-clipping true peak detected ({true_peak:.2f} dBTP).")

    is_noisy = snr_db < 22.0
    is_reverb = rt60_s >= 0.45
    is_muffled = bw_khz < 5.0

    if is_noisy and (is_reverb or is_muffled):
        defect_class: DefectClass = "mixed_environment"
        rec_mode = "dual_stage"
        rec_alpha = 0.80
        rationale = (
            f"Mixed acoustic profile detected (SNR {snr_db:.1f} dB, RT60 {rt60_s:.2f}s, "
            f"bandwidth {bw_khz:.1f} kHz). Routing through Dual-Stage Hybrid pipeline."
        )
    elif is_reverb:
        defect_class = "reverberant_room"
        rec_mode = "restoration_bwe"
        rec_alpha = 1.00
        rationale = (
            f"Room reverberation tail detected (RT60 ~{rt60_s:.2f}s). Routing to Dereverberation + BWE "
            "to suppress smeared reflections without gating phonemes."
        )
    elif is_muffled:
        defect_class = "band_limited_muffled"
        rec_mode = "restoration_bwe"
        rec_alpha = 1.00
        rationale = (
            f"Band-limited audio detected (-50 dB cutoff at {bw_khz:.1f} kHz). "
            "Routing to Bandwidth Extension (BWE) to synthesize upper vocal harmonics."
        )
    elif is_noisy:
        defect_class = "close_mic_noise"
        rec_mode = "neural_mask"
        rec_alpha = 0.80
        rationale = (
            f"Close-mic additive noise detected (SNR {snr_db:.1f} dB, full {bw_khz:.1f} kHz band). "
            "Routing to Non-Generative Spectral Mask at 80% blend (alpha=0.80) to avoid WER gating."
        )
    else:
        defect_class = "clean"
        rec_mode = "neural_mask"
        rec_alpha = 0.80
        rationale = (
            f"Clean full-band speech detected (SNR {snr_db:.1f} dB, {bw_khz:.1f} kHz). "
            "Applying gentle 80% noise floor polish and -16 LUFS normalization."
        )

    return AcousticAuditResult(
        sample_rate=sample_rate,
        channels=channels,
        duration_s=duration_s,
        has_video=has_video,
        video_codec=video_codec,
        snr_db=snr_db,
        rt60_est_s=rt60_s,
        bandwidth_cutoff_khz=bw_khz,
        integrated_lufs=lufs,
        true_peak_dbtp=true_peak,
        defect_class=defect_class,
        recommended_mode=rec_mode,  # type: ignore[arg-type]
        recommended_alpha=rec_alpha,
        rationale=rationale,
        warnings=warnings,
    )


def apply_neural_mask(
    audio: np.ndarray,
    sample_rate: int,
    alpha_blend: float = 0.80,
    stationary: bool = False,
) -> np.ndarray:
    """Non-generative spectral gating mask with alpha blending to prevent WER consonant gating."""
    x = audio.astype(np.float32, copy=False)
    if x.size < 256:
        return x

    alpha = float(np.clip(alpha_blend, 0.10, 1.00))

    def _denoise_channel(ch: np.ndarray) -> np.ndarray:
        if np.max(np.abs(ch)) < 1e-6:
            return ch
        # Dual-pass non-stationary spectral gate preserving vocal formants
        cleaned = nr.reduce_noise(
            y=ch,
            sr=sample_rate,
            stationary=stationary,
            prop_decrease=0.92,
            n_fft=1024 if sample_rate >= 32000 else 512,
            time_mask_smooth_ms=48,
            freq_mask_smooth_hz=350,
        )
        # Exact guide blend formula: Output = alpha * Enhanced + (1 - alpha) * Input
        return (alpha * cleaned + (1.0 - alpha) * ch).astype(np.float32)

    if x.ndim == 1:
        return _denoise_channel(x)
    cols = [_denoise_channel(x[:, c]) for c in range(x.shape[1])]
    return np.stack(cols, axis=1)


def apply_restoration_bwe(
    audio: np.ndarray,
    sample_rate: int,
    alpha_blend: float = 1.00,
) -> np.ndarray:
    """Spectral dereverberation + harmonic Bandwidth Extension (BWE) for muffled/reverberant audio."""
    x = audio.astype(np.float32, copy=False)
    if x.size < 512:
        return x

    alpha = float(np.clip(alpha_blend, 0.10, 1.00))

    def _restore_channel(ch: np.ndarray) -> np.ndarray:
        if np.max(np.abs(ch)) < 1e-6:
            return ch

        # 1. STFT late-reflection spectral dereverberation
        n_fft = 1024 if sample_rate >= 32000 else 512
        hop = n_fft // 4
        f, t, zxx = signal.stft(ch, fs=sample_rate, nperseg=n_fft, noverlap=n_fft - hop)
        mag = np.abs(zxx)
        phase = np.angle(zxx)

        # Estimate smeared late reverberant floor using exponentially decayed past spectral magnitude
        decay = 0.72
        late_est = np.zeros_like(mag)
        for frame_idx in range(1, mag.shape[1]):
            late_est[:, frame_idx] = decay * late_est[:, frame_idx - 1] + (1.0 - decay) * mag[:, frame_idx - 1]

        # Spectral subtraction with minimum spectral floor to preserve direct phoneme energy
        dereverb_mag = np.maximum(mag - 0.58 * late_est, 0.18 * mag)
        dereverb = signal.istft(
            dereverb_mag * np.exp(1j * phase),
            fs=sample_rate,
            nperseg=n_fft,
            noverlap=n_fft - hop,
        )[1]
        if dereverb.size > ch.size:
            dereverb = dereverb[: ch.size]
        elif dereverb.size < ch.size:
            dereverb = np.pad(dereverb, (0, ch.size - dereverb.size))

        # Clean residual noise floor before harmonic bandwidth extension
        polished = apply_neural_mask(dereverb.astype(np.float32), sample_rate, alpha_blend=0.72)

        # 2. Bandwidth Extension (BWE): synthesize upper harmonics when energy >4 kHz is missing
        nyq = sample_rate * 0.5
        if nyq > 6000.0:
            bw_khz = measure_bandwidth_cutoff_khz(polished, sample_rate)
            if bw_khz < 7.5:
                # Extract 1.6 - 3.6 kHz vocal harmonic core, normalize before non-linear harmonic
                # excitation (2f, 3f, 4f, 5f) + spectral band-folding into 4.0 - 16.0 kHz.
                bp_sos = signal.butter(
                    3,
                    [1500.0 / nyq, min(3600.0 / nyq, 0.90)],
                    btype="bandpass",
                    output="sos",
                )
                core = signal.sosfilt(bp_sos, polished.astype(np.float64))
                core_peak = max(float(np.max(np.abs(core))), 1e-6)
                core_norm = core / core_peak
                # Non-linear harmonic generator + high-band carrier modulation (3.5 kHz shift)
                t_vec = np.arange(core.size, dtype=np.float64) / float(sample_rate)
                shifted_mid = core_norm * np.cos(2.0 * np.pi * 4200.0 * t_vec)
                shifted_hi = core_norm * np.cos(2.0 * np.pi * 8800.0 * t_vec)
                excited = (
                    np.tanh(core_norm * 5.0)
                    + 0.65 * (core_norm ** 2)
                    + 0.55 * shifted_mid
                    + 0.40 * shifted_hi
                )
                hp_cut = min(4000.0 / nyq, 0.85)
                lp_cut = min(16000.0 / nyq, 0.95)
                if hp_cut < lp_cut:
                    bwe_sos = signal.butter(3, [hp_cut, lp_cut], btype="bandpass", output="sos")
                    upper_harmonics = signal.sosfilt(bwe_sos, excited)
                    core_rms = float(np.sqrt(np.mean(core ** 2) + 1e-12))
                    up_rms = float(np.sqrt(np.mean(upper_harmonics ** 2) + 1e-12))
                    scale = min(0.24 * (core_rms / max(up_rms, 1e-9)), 2.5)
                    polished = (polished.astype(np.float64) + upper_harmonics * scale).astype(np.float32)

        return np.clip(alpha * polished + (1.0 - alpha) * ch, -0.99, 0.99).astype(np.float32)

    if x.ndim == 1:
        return _restore_channel(x)
    cols = [_restore_channel(x[:, c]) for c in range(x.shape[1])]
    return np.stack(cols, axis=1)


def normalize_itu_bs1770(
    audio: np.ndarray,
    sample_rate: int,
    target_lufs: float = -16.0,
    true_peak_limit_dbtp: float = -1.0,
) -> np.ndarray:
    """Normalize audio to target integrated LUFS with soft true-peak limiting."""
    x = audio.astype(np.float64, copy=False)
    if x.size == 0 or np.max(np.abs(x)) < 1e-6:
        return audio.astype(np.float32, copy=False)

    current_lufs, _ = measure_loudness_and_peak(x, sample_rate)
    if current_lufs > -65.0:
        gain_db = float(np.clip(target_lufs - current_lufs, -24.0, 24.0))
        x = x * (10.0 ** (gain_db / 20.0))

    # Enforce true-peak ceiling via soft-knee limiter
    limit_lin = 10.0 ** (true_peak_limit_dbtp / 20.0)
    _, peak_dbtp = measure_loudness_and_peak(x, sample_rate)
    if peak_dbtp > true_peak_limit_dbtp:
        peak_lin = 10.0 ** (peak_dbtp / 20.0)
        x = x * (limit_lin / max(peak_lin, 1e-6))

    return np.clip(x, -limit_lin, limit_lin).astype(np.float32)


def apply_volume_boost_and_limiter(
    audio: np.ndarray,
    boost_db: float = 12.0,
    ceiling_dbtp: float = -1.0,
    maximizer_intensity: float = 0.0,
    bass_punch_db: float = 0.0,
    clarity_boost_db: float = 0.0,
    sample_rate: int = 48000,
) -> np.ndarray:
    """Apply psychoacoustic bass/clarity, RMS loudness maximizer (up to +30 dB), and soft-knee brickwall limiter."""
    if audio.size == 0:
        return audio.astype(np.float32, copy=False)
    if boost_db <= 0.05 and maximizer_intensity <= 0.01 and bass_punch_db <= 0.05 and clarity_boost_db <= 0.05:
        return audio.astype(np.float32, copy=False)

    work = audio.astype(np.float64, copy=False)
    nyq = sample_rate * 0.5

    # 1. Psychoacoustic bass punch (virtual 2nd-harmonic warmth for small laptop speakers) + clarity presence
    if bass_punch_db > 0.1 and nyq > 400.0:
        lp_sos = signal.butter(2, [45.0 / nyq, min(140.0 / nyq, 0.4)], btype="bandpass", output="sos")
        sub = signal.sosfilt(lp_sos, work, axis=0)
        sub_harm = np.tanh(sub * 3.0) * (10.0 ** ((bass_punch_db - 10.0) / 20.0))
        work = work + sub * (0.28 * (bass_punch_db / 6.0)) + sub_harm * 0.35

    if clarity_boost_db > 0.1 and nyq > 6000.0:
        pres_sos = signal.butter(2, [2400.0 / nyq, min(7500.0 / nyq, 0.85)], btype="bandpass", output="sos")
        pres = signal.sosfilt(pres_sos, work, axis=0)
        work = work + pres * (0.25 * (clarity_boost_db / 6.0))

    # 2. Noise-gated RMS Loudness Maximizer (lifts quiet dialogue/music without pumping silence hiss)
    intensity = float(np.clip(maximizer_intensity, 0.0, 1.0))
    if intensity > 0.01:
        win = min(work.shape[0], max(16, int(0.025 * sample_rate)))
        kernel = np.ones(win, dtype=np.float64) / win
        mono_sq = np.mean(work ** 2, axis=1) if work.ndim > 1 else work ** 2
        env = np.sqrt(np.convolve(mono_sq, kernel, mode="same") + 1e-12)
        env_db = 20.0 * np.log10(env + 1e-9)
        # Only lift active signal above -52 dBFS noise floor toward -10 dBFS loudness target
        active = env_db > -52.0
        gain_db_curve = np.zeros_like(env_db)
        desired_lift = np.clip((-10.0 - env_db) * (0.55 * intensity), 0.0, 14.0 * intensity)
        gain_db_curve[active] = desired_lift[active]
        gain_lin = 10.0 ** (gain_db_curve / 20.0)
        work = work * (gain_lin[:, None] if work.ndim > 1 else gain_lin)

    # 3. Preamp Gain (0..+30 dB) + Inter-sample safe Soft-Knee Brickwall Limiter
    gain = 10.0 ** (float(np.clip(boost_db, 0.0, 30.0)) / 20.0)
    limit = 10.0 ** (float(ceiling_dbtp) / 20.0)
    driven = work * gain
    threshold = limit * 0.45
    abs_x = np.abs(driven)
    over = abs_x > threshold
    if np.any(over):
        excess = (abs_x[over] - threshold) / max(limit - threshold, 1e-6)
        compressed = threshold + (limit - threshold) * np.tanh(excess)
        driven = driven.copy()
        driven[over] = np.sign(driven[over]) * compressed
    out = np.clip(driven, -limit, limit)

    # Enforce 4x oversampled true-peak ceiling cleanly so extreme drive never overshoots ceiling_dbtp
    if out.shape[0] >= 16:
        upsampled = signal.resample_poly(out, 4, 1, axis=0)
        tp = float(np.max(np.abs(upsampled)))
        if tp > limit:
            out = out * (limit / max(tp, 1e-6))
    return out.astype(np.float32)
