"""Production media & bit-exact video stream-copy pipeline using FFmpeg and SONIQ DSP."""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np
from scipy.io import wavfile

from app.dsp.biquad_eq import (
    apply_multiband_compressor,
    apply_parametric_eq,
    apply_spatial_audio,
    get_eq_preset_bands,
)
from app.dsp.enhancement import (
    apply_neural_mask,
    apply_restoration_bwe,
    apply_volume_boost_and_limiter,
    audit_signal,
    measure_bandwidth_cutoff_khz,
    measure_loudness_and_peak,
    normalize_itu_bs1770,
    resample_anti_aliased,
)
from app.models import AcousticAuditResult, EnhanceJobResult, EnhancementConfig

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}


def probe_media(path: Path) -> dict[str, Any]:
    """Inspect media container streams via ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    raw = subprocess.check_output(cmd, text=True)
    return json.loads(raw)


def compute_video_stream_sha256(path: Path) -> str | None:
    """Compute SHA-256 of the elementary compressed video packets without decoding."""
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(path),
        "-map",
        "0:v:0",
        "-c:v",
        "copy",
        "-f",
        "rawvideo",
        "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    hasher = hashlib.sha256()
    assert proc.stdout is not None
    while True:
        chunk = proc.stdout.read(1024 * 256)
        if not chunk:
            break
        hasher.update(chunk)
    _, stderr = proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe/ffmpeg video hash failed: {stderr.decode(errors='ignore')}")
    return hasher.hexdigest()


def decode_audio_ffmpeg(path: Path, sample_rate: int | None = None) -> tuple[np.ndarray, int, int]:
    """Decode audio stream from any audio/video container into float32 array (N, C)."""
    info = probe_media(path)
    audio_streams = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not audio_streams:
        raise ValueError(f"No audio stream found in {path.name}")

    a0 = audio_streams[0]
    native_sr = int(a0.get("sample_rate") or 48000)
    channels = min(int(a0.get("channels") or 1), 2)
    target_sr = sample_rate or native_sr

    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(path),
        "-map",
        "0:a:0",
        "-vn",
        "-acodec",
        "pcm_f32le",
        "-ar",
        str(target_sr),
        "-ac",
        str(channels),
        "-f",
        "f32le",
        "-",
    ]
    pcm_bytes = subprocess.check_output(cmd)
    samples = np.frombuffer(pcm_bytes, dtype=np.float32)
    if channels > 1:
        samples = samples.reshape(-1, channels)
    return samples.copy(), target_sr, native_sr


def run_ffmpeg_dsp_filter(
    input_wav: Path,
    output_wav: Path,
    filter_expr: str,
) -> None:
    """Run an FFmpeg audio filter baseline (e.g., afftdn or arnndn)."""
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(input_wav),
        "-af",
        filter_expr,
        "-c:a",
        "pcm_f32le",
        str(output_wav),
    ]
    subprocess.check_call(cmd)


def write_wav_float32(path: Path, audio: np.ndarray, sample_rate: int) -> None:
    """Write float32 WAV file cleanly."""
    wavfile.write(str(path), sample_rate, np.clip(audio, -1.0, 1.0).astype(np.float32))


def audit_media_file(path: Path) -> AcousticAuditResult:
    """Decode native audio and perform Diagnostic Acoustic Audit."""
    info = probe_media(path)
    video_streams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    has_video = len(video_streams) > 0
    video_codec = video_streams[0].get("codec_name") if has_video else None

    audio, sr, _ = decode_audio_ffmpeg(path, sample_rate=None)
    return audit_signal(audio, sr, has_video=has_video, video_codec=video_codec)


def enhance_audio_array(
    audio: np.ndarray,
    src_sr: int,
    config: EnhancementConfig,
    audit: AcousticAuditResult | None = None,
) -> tuple[np.ndarray, int, str, float]:
    """Execute the full Step 1->2->3 speech enhancement & SONIQ EQ chain in memory."""
    target_sr = config.sample_rate
    work = resample_anti_aliased(audio, src_sr, target_sr)

    if audit is None:
        audit = audit_signal(audio, src_sr)

    if config.mode == "auto":
        mode = audit.recommended_mode
        alpha = audit.recommended_alpha
    else:
        mode = config.mode
        alpha = config.alpha_blend

    if mode == "neural_mask":
        work = apply_neural_mask(work, target_sr, alpha_blend=alpha)
    elif mode == "restoration_bwe":
        work = apply_restoration_bwe(work, target_sr, alpha_blend=alpha)
    elif mode == "dual_stage":
        # Stage 1: dereverb + BWE; Stage 2: 80% neural mask floor polish
        work = apply_restoration_bwe(work, target_sr, alpha_blend=1.0)
        work = apply_neural_mask(work, target_sr, alpha_blend=min(alpha, 0.85))
    elif mode == "dsp_wiener":
        work = apply_neural_mask(work, target_sr, alpha_blend=alpha, stationary=True)
    # bypass leaves signal untouched

    bands = config.eq_bands if config.eq_bands else get_eq_preset_bands(config.eq_preset)
    if config.eq_preset != "flat" or config.eq_bands:
        work, _ = apply_parametric_eq(work, target_sr, bands)

    if config.multiband_comp_enabled:
        work = apply_multiband_compressor(work, target_sr)

    if config.spatial_mode != "stereo":
        work = apply_spatial_audio(work, target_sr, config.spatial_mode)

    if config.normalize_loudness:
        work = normalize_itu_bs1770(
            work,
            target_sr,
            target_lufs=config.target_lufs,
            true_peak_limit_dbtp=config.true_peak_limit_dbtp,
        )

    if (
        config.volume_boost_db > 0.05
        or config.maximizer_intensity > 0.01
        or config.bass_punch_db > 0.05
        or config.clarity_boost_db > 0.05
    ):
        work = apply_volume_boost_and_limiter(
            work,
            boost_db=config.volume_boost_db,
            ceiling_dbtp=config.true_peak_limit_dbtp,
            maximizer_intensity=config.maximizer_intensity,
            bass_punch_db=config.bass_punch_db,
            clarity_boost_db=config.clarity_boost_db,
            sample_rate=target_sr,
        )

    return work, target_sr, mode, alpha


def process_media_file(
    input_path: Path,
    output_dir: Path,
    config: EnhancementConfig,
) -> EnhanceJobResult:
    """Process audio or video file end-to-end with bit-exact video stream-copying."""
    output_dir.mkdir(parents=True, exist_ok=True)
    job_id = uuid.uuid4().hex[:12]

    info = probe_media(input_path)
    video_streams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    has_video = len(video_streams) > 0 and input_path.suffix.lower() in VIDEO_EXTENSIONS
    video_codec = video_streams[0].get("codec_name") if has_video else None

    video_sha_before = compute_video_stream_sha256(input_path) if has_video else None

    t0 = time.perf_counter()
    raw_audio, native_sr, _ = decode_audio_ffmpeg(input_path, sample_rate=None)
    audit = audit_signal(raw_audio, native_sr, has_video=has_video, video_codec=video_codec)

    enhanced, out_sr, applied_mode, applied_alpha = enhance_audio_array(
        raw_audio, native_sr, config, audit=audit
    )

    stem = input_path.stem
    tmp_wav = output_dir / f"{job_id}_audio.wav"
    write_wav_float32(tmp_wav, enhanced, out_sr)

    video_sha_after: str | None = None
    video_copied = False
    video_verified = False

    if has_video:
        ext = input_path.suffix.lower()
        out_filename = f"{stem}_soniq_{job_id}{ext}"
        out_path = output_dir / out_filename
        audio_codec = "libopus" if ext == ".webm" else "aac"
        audio_bitrate = "256k" if audio_codec == "aac" else "192k"

        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(input_path),
            "-i",
            str(tmp_wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            audio_codec,
            "-b:a",
            audio_bitrate,
            "-shortest",
            str(out_path),
        ]
        subprocess.check_call(cmd)
        tmp_wav.unlink(missing_ok=True)

        video_copied = True
        video_sha_after = compute_video_stream_sha256(out_path)
        video_verified = bool(video_sha_before and video_sha_before == video_sha_after)
    else:
        out_filename = f"{stem}_soniq_{job_id}.wav"
        out_path = output_dir / out_filename
        tmp_wav.replace(out_path)

    elapsed = max(time.perf_counter() - t0, 1e-4)
    duration_s = max(audit.duration_s, 1e-3)
    rtf = round(elapsed / duration_s, 4)
    speed_x = round(duration_s / elapsed, 2)

    after_lufs, after_tp = measure_loudness_and_peak(enhanced, out_sr)
    after_bw = measure_bandwidth_cutoff_khz(enhanced, out_sr)

    return EnhanceJobResult(
        job_id=job_id,
        input_filename=input_path.name,
        output_filename=out_filename,
        download_url=f"/api/v1/outputs/{out_filename}",
        audit=audit,
        applied_mode=applied_mode,
        applied_alpha=applied_alpha,
        processing_time_s=round(elapsed, 3),
        rtf=rtf,
        speed_x_rt=speed_x,
        before_lufs=audit.integrated_lufs,
        after_lufs=after_lufs,
        after_true_peak_dbtp=after_tp,
        before_bandwidth_khz=audit.bandwidth_cutoff_khz,
        after_bandwidth_khz=after_bw,
        video_stream_copied=video_copied,
        video_sha256_before=video_sha_before,
        video_sha256_after=video_sha_after,
        video_bit_exact_verified=video_verified,
    )
