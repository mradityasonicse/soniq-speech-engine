"""Objective Speech Enhancement & Bit-Exact Video Verification Benchmark Suite."""

from __future__ import annotations

import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

import numpy as np
from pystoi import stoi
from scipy import signal

from app.dsp.enhancement import (
    apply_neural_mask,
    apply_restoration_bwe,
    estimate_snr_and_rt60,
    measure_bandwidth_cutoff_khz,
    measure_loudness_and_peak,
    normalize_itu_bs1770,
    resample_anti_aliased,
)
from app.dsp.media_pipeline import (
    compute_video_stream_sha256,
    decode_audio_ffmpeg,
    process_media_file,
    run_ffmpeg_dsp_filter,
    write_wav_float32,
)
from app.models import BenchmarkEntry, BenchmarkRunResponse, EnhancementConfig


def _synthesize_clean_speech_like(sr: int = 48000, duration_s: float = 3.0) -> np.ndarray:
    """Synthesize deterministic voiced formants + consonant bursts spanning 120 Hz–16 kHz."""
    rng = np.random.default_rng(42)
    n = int(sr * duration_s)
    t = np.arange(n, dtype=np.float64) / float(sr)

    # Pitch contour + harmonic stack simulating vocal folds & upper sibilance
    f0 = 135.0 + 18.0 * np.sin(2.0 * np.pi * 1.4 * t)
    phase = 2.0 * np.pi * np.cumsum(f0) / float(sr)
    voiced = np.zeros(n, dtype=np.float64)
    for k in range(1, 36):
        amp = 1.0 / (k ** 1.15)
        voiced += amp * np.sin(k * phase)

    # Amplitude syllable modulation + brief pauses for realistic VAD & SNR measurement
    syllable_env = 0.5 * (1.0 + np.sin(2.0 * np.pi * 3.2 * t - 0.6))
    pause_mask = np.where((t > 0.85) & (t < 1.15), 0.02, 1.0)
    pause_mask = np.where((t > 2.05) & (t < 2.30), 0.02, pause_mask)

    # Sibilant high-frequency consonant bursts (4-14 kHz)
    sibilance = rng.normal(0.0, 0.08, size=n)
    sib_sos = signal.butter(3, [4200.0 / (sr * 0.5), 14500.0 / (sr * 0.5)], btype="bandpass", output="sos")
    sibilance = signal.sosfilt(sib_sos, sibilance) * np.where(np.sin(2.0 * np.pi * 3.2 * t) > 0.75, 1.0, 0.0)

    clean = (voiced * syllable_env + sibilance) * pause_mask
    clean = clean / max(float(np.max(np.abs(clean))), 1e-6) * 0.45
    return clean.astype(np.float32)


def _create_defect_scenarios(clean: np.ndarray, sr: int) -> dict[str, np.ndarray]:
    """Produce the 3 canonical Acoustic Defect Split inputs from the guide."""
    rng = np.random.default_rng(108)
    n = clean.size

    # 1. Close-mic additive noise (HVAC hum + broadband chatter floor)
    hum = 0.045 * np.sin(2.0 * np.pi * 120.0 * (np.arange(n) / sr))
    broadband = rng.normal(0.0, 0.04, size=n)
    noisy = np.clip(clean + hum + broadband, -0.98, 0.98).astype(np.float32)

    # 2. Reverberant room (~0.75s RT60 impulse tail)
    ir_len = int(0.75 * sr)
    ir_t = np.arange(ir_len, dtype=np.float64) / float(sr)
    rir = rng.normal(0.0, 1.0, size=ir_len) * np.exp(-6.9078 * ir_t / 0.75)
    rir[0] = 1.0
    rir = rir / np.sqrt(np.sum(rir ** 2))
    reverb = signal.fftconvolve(clean.astype(np.float64), rir)[:n]
    reverb = (reverb / max(float(np.max(np.abs(reverb))), 1e-6) * 0.55).astype(np.float32)

    # 3. Muffled phone band (250 Hz - 3,600 Hz telephony codec simulation)
    lp_sos = signal.butter(10, [250.0 / (sr * 0.5), 3600.0 / (sr * 0.5)], btype="bandpass", output="sos")
    muffled = signal.sosfilt(lp_sos, clean.astype(np.float64)).astype(np.float32)

    return {
        "Close-Mic Noise": noisy,
        "Reverb Room (0.75s RT60)": reverb,
        "Muffled Phone (3.6 kHz)": muffled,
    }


def _compute_estoi(clean_48k: np.ndarray, test_48k: np.ndarray, sr: int) -> float:
    clean_16k = resample_anti_aliased(clean_48k, sr, 16000)
    test_16k = resample_anti_aliased(test_48k, sr, 16000)
    n = min(clean_16k.size, test_16k.size)
    if n < 3200:
        return 0.0
    val = float(stoi(clean_16k[:n], test_16k[:n], 16000, extended=True))
    return round(float(np.clip(val, 0.0, 1.0)), 3)


def _verify_video_stream_copy(tmp_dir: Path) -> tuple[bool, str]:
    """Generate a synthetic 1080p H.264 MP4 clip, enhance via stream copy, and verify SHA-256."""
    src_mp4 = tmp_dir / "synthetic_1080p.mp4"
    out_dir = tmp_dir / "out"
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=1280x720:rate=30:duration=1.5",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:sample_rate=48000:duration=1.5",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(src_mp4),
    ]
    subprocess.check_call(cmd)
    result = process_media_file(
        src_mp4,
        out_dir,
        EnhancementConfig(mode="neural_mask", alpha_blend=0.80, eq_preset="flat"),
    )
    sha = result.video_sha256_after or compute_video_stream_sha256(src_mp4) or ""
    return result.video_bit_exact_verified, sha


def run_benchmark_suite() -> BenchmarkRunResponse:
    """Execute the empirical Defect-Split & Video Stream-Copy verification suite."""
    sr = 48000
    duration_s = 3.0
    clean = _synthesize_clean_speech_like(sr=sr, duration_s=duration_s)
    scenarios = _create_defect_scenarios(clean, sr=sr)

    entries: list[BenchmarkEntry] = []

    with tempfile.TemporaryDirectory(prefix="soniq_bench_") as tmp_str:
        tmp_dir = Path(tmp_str)
        video_ok, video_sha = _verify_video_stream_copy(tmp_dir)

        for scen_name, degraded in scenarios.items():
            raw_snr, _ = estimate_snr_and_rt60(degraded, sr)
            in_wav = tmp_dir / "in.wav"
            afftdn_wav = tmp_dir / "afftdn.wav"
            write_wav_float32(in_wav, degraded, sr)

            def _ffmpeg_afftdn(sig: np.ndarray) -> np.ndarray:
                run_ffmpeg_dsp_filter(in_wav, afftdn_wav, "afftdn=nf=-25")
                out_sig, _, _ = decode_audio_ffmpeg(afftdn_wav, sample_rate=sr)
                return out_sig

            runners: list[tuple[str, str, Callable[[np.ndarray], np.ndarray]]] = [
                ("Raw Unprocessed", "Baseline", lambda s: s),
                ("FFmpeg afftdn (Wiener)", "Traditional DSP", _ffmpeg_afftdn),
                (
                    "Neural Mask (80% Blend)",
                    "Non-Generative Mask",
                    lambda s: normalize_itu_bs1770(apply_neural_mask(s, sr, alpha_blend=0.80), sr),
                ),
                (
                    "Neural Mask (100% Gate)",
                    "Non-Generative Mask",
                    lambda s: normalize_itu_bs1770(apply_neural_mask(s, sr, alpha_blend=1.00), sr),
                ),
                (
                    "Restoration + BWE (100%)",
                    "Generative / Spectral BWE",
                    lambda s: normalize_itu_bs1770(apply_restoration_bwe(s, sr, alpha_blend=1.00), sr),
                ),
            ]

            for engine_name, category, fn in runners:
                t0 = time.perf_counter()
                out = fn(degraded)
                elapsed = max(time.perf_counter() - t0, 1e-4)
                rtf = round(elapsed / duration_s, 4)
                speed_x = round(duration_s / elapsed, 1)

                estoi = _compute_estoi(clean, out, sr)
                out_snr, _ = estimate_snr_and_rt60(out, sr)
                bw_khz = measure_bandwidth_cutoff_khz(out, sr)
                lufs, tp = measure_loudness_and_peak(out, sr)

                entries.append(
                    BenchmarkEntry(
                        engine_name=engine_name,
                        category=category,
                        scenario=scen_name,
                        rtf=rtf,
                        speed_x_rt=speed_x,
                        estoi=estoi,
                        snr_delta_db=round(out_snr - raw_snr, 2),
                        bandwidth_khz=bw_khz,
                        integrated_lufs=lufs,
                        true_peak_dbtp=tp,
                    )
                )

    return BenchmarkRunResponse(
        sample_rate=sr,
        clip_duration_s=duration_s,
        video_bit_exact_passed=video_ok,
        video_sha256=video_sha,
        entries=entries,
    )
