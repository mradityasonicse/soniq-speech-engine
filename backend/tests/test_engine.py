"""Unit and integration tests for SONIQ AI Speech Enhancement Engine."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient
from scipy import signal

from app.benchmarks.suite import _create_defect_scenarios, _synthesize_clean_speech_like
from app.dsp.biquad_eq import apply_parametric_eq, get_eq_preset_bands
from app.dsp.enhancement import (
    apply_neural_mask,
    apply_restoration_bwe,
    apply_volume_boost_and_limiter,
    audit_signal,
    estimate_snr_and_rt60,
    measure_bandwidth_cutoff_khz,
    measure_loudness_and_peak,
    normalize_itu_bs1770,
)
from app.dsp.live_device import CircularRingBuffer, RealTimeSpeechProcessor
from app.main import app
from app.models import EnhancementConfig


def test_diagnostic_acoustic_audit_routing() -> None:
    sr = 48000
    clean = _synthesize_clean_speech_like(sr=sr, duration_s=2.5)
    scenarios = _create_defect_scenarios(clean, sr=sr)

    noise_audit = audit_signal(scenarios["Close-Mic Noise"], sr)
    assert noise_audit.defect_class == "close_mic_noise"
    assert noise_audit.recommended_mode == "neural_mask"
    assert noise_audit.recommended_alpha == 0.80

    reverb_audit = audit_signal(scenarios["Reverb Room (0.75s RT60)"], sr)
    assert reverb_audit.defect_class in {"reverberant_room", "mixed_environment"}
    assert reverb_audit.recommended_mode in {"restoration_bwe", "dual_stage"}

    muffled_audit = audit_signal(scenarios["Muffled Phone (3.6 kHz)"], sr)
    assert muffled_audit.bandwidth_cutoff_khz < 4.5
    assert muffled_audit.recommended_mode in {"restoration_bwe", "dual_stage"}


def test_neural_mask_alpha_blend_and_bwe() -> None:
    sr = 48000
    clean = _synthesize_clean_speech_like(sr=sr, duration_s=2.5)
    scenarios = _create_defect_scenarios(clean, sr=sr)

    noisy = scenarios["Close-Mic Noise"]
    raw_snr, _ = estimate_snr_and_rt60(noisy, sr)
    masked_80 = apply_neural_mask(noisy, sr, alpha_blend=0.80)
    new_snr, _ = estimate_snr_and_rt60(masked_80, sr)
    assert new_snr >= raw_snr

    muffled = scenarios["Muffled Phone (3.6 kHz)"]
    bw_before = measure_bandwidth_cutoff_khz(muffled, sr)
    restored = apply_restoration_bwe(muffled, sr, alpha_blend=1.00)
    bw_after = measure_bandwidth_cutoff_khz(restored, sr)
    assert bw_before < 4.5
    assert bw_after > bw_before + 2.0


def test_itu_bs1770_normalization_and_eq() -> None:
    sr = 48000
    clean = _synthesize_clean_speech_like(sr=sr, duration_s=2.0) * 0.2
    bands = get_eq_preset_bands("broadcast_voice")
    eq_audio, _ = apply_parametric_eq(clean, sr, bands)
    norm = normalize_itu_bs1770(eq_audio, sr, target_lufs=-16.0, true_peak_limit_dbtp=-1.0)
    lufs, tp = measure_loudness_and_peak(norm, sr)
    assert abs(lufs - (-16.0)) <= 0.6
    assert tp <= -0.95

    boosted = apply_volume_boost_and_limiter(
        norm,
        boost_db=24.0,
        ceiling_dbtp=-1.0,
        maximizer_intensity=0.85,
        bass_punch_db=6.0,
        clarity_boost_db=6.0,
        sample_rate=sr,
    )
    boosted_lufs, boosted_tp = measure_loudness_and_peak(boosted, sr)
    assert boosted_lufs > lufs + 6.5
    assert boosted_tp <= -0.90


def test_circular_ring_buffer_and_realtime_processor() -> None:
    ring = CircularRingBuffer(capacity_frames=512, channels=2)
    a = np.ones((256, 2), dtype=np.float32) * 0.25
    b = np.ones((256, 2), dtype=np.float32) * 0.50
    ring.write(a)
    ring.write(b)
    assert ring.available_frames == 512
    out1 = ring.read(256)
    out2 = ring.read(256)
    assert np.allclose(out1, 0.25)
    assert np.allclose(out2, 0.50)

    # Underrun tracking
    _ = ring.read(128)
    assert ring.underruns == 1

    # Realtime sample-rate mismatch handling (16kHz -> 48kHz)
    proc = RealTimeSpeechProcessor(sample_rate=48000, config=EnhancementConfig(alpha_blend=0.80))
    block_16k = np.random.default_rng(7).normal(0.0, 0.05, size=(512, 1)).astype(np.float32)
    out_48k = proc.process_block(block_16k, input_sr=16000)
    assert out_48k.shape == (1536, 2)
    assert np.all(np.isfinite(out_48k))

    # Whole-system smooth playback boost verification (+12 dB must increase RMS cleanly without boundary clicks)
    boost_proc = RealTimeSpeechProcessor(
        sample_rate=48000,
        config=EnhancementConfig(
            mode="bypass",
            volume_boost_db=12.0,
            maximizer_intensity=0.55,
            bass_punch_db=2.5,
            clarity_boost_db=2.0,
            eq_preset="flat",
        ),
    )
    t_full = np.arange(8192, dtype=np.float32) / 48000.0
    tone_full = (np.sin(2.0 * np.pi * 440.0 * t_full) * 0.05).astype(np.float32)
    stereo_full = np.stack([tone_full, tone_full], axis=1)
    blocks = [boost_proc.process_block(stereo_full[i : i + 1024], input_sr=48000) for i in range(0, 8192, 1024)]
    out_b1, out_b2 = blocks[-2], blocks[-1]
    in_rms = float(np.sqrt(np.mean(stereo_full[-1024:] ** 2)))
    out_rms = float(np.sqrt(np.mean(out_b2 ** 2)))
    assert out_rms > in_rms * 3.0
    # Continuity across block boundary: sample jump must remain smooth (no filter-reset step click)
    boundary_diff = float(np.max(np.abs(out_b2[0] - out_b1[-1])))
    max_intra_diff = float(np.max(np.abs(np.diff(out_b2, axis=0))))
    assert boundary_diff <= max_intra_diff * 1.5


def test_fastapi_health_devices_and_bit_exact_mp4(tmp_path: Path) -> None:
    client = TestClient(app)

    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_dev = client.get("/api/v1/devices")
    assert r_dev.status_code == 200
    assert isinstance(r_dev.json(), list)

    r_eq = client.post(
        "/api/v1/eq/response",
        json=[b.model_dump() for b in get_eq_preset_bands("harman_over_ear")],
    )
    assert r_eq.status_code == 200
    assert len(r_eq.json()) == 128

    src_mp4 = tmp_path / "clip.mp4"
    subprocess.check_call(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=640x360:rate=30:duration=1.2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=520:sample_rate=48000:duration=1.2",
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
    )

    with src_mp4.open("rb") as f:
        r_enh = client.post(
            "/api/v1/enhance",
            files={"file": ("clip.mp4", f, "video/mp4")},
            data={"config_json": '{"mode":"neural_mask","alpha_blend":0.80,"volume_boost_db":0.0,"maximizer_intensity":0.0,"bass_punch_db":0.0,"clarity_boost_db":0.0,"multiband_comp_enabled":false,"eq_preset":"broadcast_voice"}'},
        )
    assert r_enh.status_code == 200, r_enh.text
    data = r_enh.json()
    assert data["video_stream_copied"] is True
    assert data["video_bit_exact_verified"] is True
    assert data["video_sha256_before"] == data["video_sha256_after"]
    assert abs(data["after_lufs"] - (-16.0)) <= 1.0

    r_win = client.get("/api/v1/windows/volume")
    assert r_win.status_code == 200
    assert "master_volume_pct" in r_win.json()

    # Favicon & empty upload edge cases
    r_ico = client.get("/favicon.ico")
    assert r_ico.status_code == 200
    r_svg = client.get("/favicon.svg")
    assert r_svg.status_code == 200
    r_home = client.get("/")
    assert r_home.status_code == 200
    r_empty = client.post("/api/v1/audit", files={"file": ("empty.wav", b"", "audio/wav")})
    assert r_empty.status_code == 400
