"""SONIQ EQ & Spatial Control Plane: 24-band biquad EQ, AutoEq targets, multiband dynamics, and spatial modes."""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np
from scipy import signal

from app.models import EQBandConfig, EQPresetName, SpatialMode

# Standard 10-band center frequencies; extended to 24 parametric slots when customized.
TEN_BAND_FREQS = [31.5, 63.0, 125.0, 250.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0]


def get_eq_preset_bands(preset: EQPresetName) -> list[EQBandConfig]:
    """Return parametric EQ bands aligned to AutoEq / broadcast target curves."""
    if preset == "harman_over_ear":
        specs = [
            (0, "low_shelf", 105.0, 3.8, 0.71),
            (1, "peaking", 220.0, -1.5, 1.20),
            (2, "peaking", 1000.0, 0.5, 1.00),
            (3, "peaking", 3000.0, 3.2, 1.35),
            (4, "peaking", 5800.0, -2.0, 2.20),
            (5, "high_shelf", 10000.0, 1.8, 0.71),
        ]
    elif preset == "harman_in_ear":
        specs = [
            (0, "low_shelf", 95.0, 4.5, 0.71),
            (1, "peaking", 250.0, -1.8, 1.15),
            (2, "peaking", 2800.0, 4.0, 1.40),
            (3, "peaking", 7500.0, -1.5, 2.50),
            (4, "high_shelf", 11500.0, 1.4, 0.71),
        ]
    elif preset == "broadcast_voice":
        specs = [
            (0, "high_pass", 80.0, 0.0, 0.71),
            (1, "peaking", 160.0, 1.5, 1.20),
            (2, "peaking", 380.0, -2.2, 1.60),
            (3, "peaking", 3200.0, 2.6, 1.20),
            (4, "peaking", 6500.0, -1.2, 2.40),
            (5, "high_shelf", 10500.0, 2.0, 0.71),
        ]
    else:
        specs = [(i, "peaking", f, 0.0, 1.41) for i, f in enumerate(TEN_BAND_FREQS)]

    return [
        EQBandConfig(
            index=idx,
            filter_type=ftype,  # type: ignore[arg-type]
            freq_hz=freq,
            gain_db=gain,
            q=q,
            enabled=True,
        )
        for idx, ftype, freq, gain, q in specs
    ]


def _design_biquad(band: EQBandConfig, sample_rate: int) -> tuple[np.ndarray, np.ndarray]:
    """Compute RBJ Audio EQ Cookbook biquad (b, a) coefficients."""
    nyq = sample_rate * 0.5
    fc = min(max(band.freq_hz, 20.0), nyq * 0.94)
    w0 = 2.0 * math.pi * fc / sample_rate
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    q = max(band.q, 0.1)
    alpha = sin_w0 / (2.0 * q)
    a_amp = 10.0 ** (band.gain_db / 40.0)

    if band.filter_type == "peaking":
        b0 = 1.0 + alpha * a_amp
        b1 = -2.0 * cos_w0
        b2 = 1.0 - alpha * a_amp
        a0 = 1.0 + alpha / a_amp
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha / a_amp
    elif band.filter_type == "low_shelf":
        sqrt_a = math.sqrt(a_amp)
        shelf_alpha = sin_w0 / 2.0 * math.sqrt((a_amp + 1.0 / a_amp) * (1.0 / max(q, 0.2) - 1.0) + 2.0)
        b0 = a_amp * ((a_amp + 1.0) - (a_amp - 1.0) * cos_w0 + 2.0 * sqrt_a * shelf_alpha)
        b1 = 2.0 * a_amp * ((a_amp - 1.0) - (a_amp + 1.0) * cos_w0)
        b2 = a_amp * ((a_amp + 1.0) - (a_amp - 1.0) * cos_w0 - 2.0 * sqrt_a * shelf_alpha)
        a0 = (a_amp + 1.0) + (a_amp - 1.0) * cos_w0 + 2.0 * sqrt_a * shelf_alpha
        a1 = -2.0 * ((a_amp - 1.0) + (a_amp + 1.0) * cos_w0)
        a2 = (a_amp + 1.0) + (a_amp - 1.0) * cos_w0 - 2.0 * sqrt_a * shelf_alpha
    elif band.filter_type == "high_shelf":
        sqrt_a = math.sqrt(a_amp)
        shelf_alpha = sin_w0 / 2.0 * math.sqrt((a_amp + 1.0 / a_amp) * (1.0 / max(q, 0.2) - 1.0) + 2.0)
        b0 = a_amp * ((a_amp + 1.0) + (a_amp - 1.0) * cos_w0 + 2.0 * sqrt_a * shelf_alpha)
        b1 = -2.0 * a_amp * ((a_amp - 1.0) + (a_amp + 1.0) * cos_w0)
        b2 = a_amp * ((a_amp + 1.0) + (a_amp - 1.0) * cos_w0 - 2.0 * sqrt_a * shelf_alpha)
        a0 = (a_amp + 1.0) - (a_amp - 1.0) * cos_w0 + 2.0 * sqrt_a * shelf_alpha
        a1 = 2.0 * ((a_amp - 1.0) - (a_amp + 1.0) * cos_w0)
        a2 = (a_amp + 1.0) - (a_amp - 1.0) * cos_w0 - 2.0 * sqrt_a * shelf_alpha
    elif band.filter_type == "low_pass":
        b0 = (1.0 - cos_w0) / 2.0
        b1 = 1.0 - cos_w0
        b2 = (1.0 - cos_w0) / 2.0
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha
    else:  # high_pass
        b0 = (1.0 + cos_w0) / 2.0
        b1 = -(1.0 + cos_w0)
        b2 = (1.0 + cos_w0) / 2.0
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha

    b = np.array([b0 / a0, b1 / a0, b2 / a0], dtype=np.float64)
    a = np.array([1.0, a1 / a0, a2 / a0], dtype=np.float64)
    return b, a


def build_eq_sos(bands: Sequence[EQBandConfig], sample_rate: int) -> np.ndarray | None:
    """Compile enabled parametric EQ bands into second-order sections (SOS)."""
    active_sections: list[np.ndarray] = []
    for band in bands[:24]:
        if not band.enabled:
            continue
        if band.filter_type in {"peaking", "low_shelf", "high_shelf"} and abs(band.gain_db) < 0.05:
            continue
        b, a = _design_biquad(band, sample_rate)
        active_sections.append(np.concatenate([b, a]))
    if not active_sections:
        return None
    return np.vstack(active_sections)


def apply_parametric_eq(
    audio: np.ndarray,
    sample_rate: int,
    bands: Sequence[EQBandConfig],
    zi: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray | None]:
    """Apply up to 24 biquad bands to mono (N,) or multi-channel (N, C) audio."""
    sos = build_eq_sos(bands, sample_rate)
    if sos is None:
        return audio, None

    x = audio.astype(np.float64, copy=False)
    if zi is None:
        if x.ndim == 1:
            y = signal.sosfilt(sos, x)
            return y.astype(np.float32), None
        y = signal.sosfilt(sos, x, axis=0)
        return y.astype(np.float32), None

    if x.ndim == 1:
        y, next_zi = signal.sosfilt(sos, x, zi=zi)
    else:
        y, next_zi = signal.sosfilt(sos, x, axis=0, zi=zi)
    return y.astype(np.float32), next_zi


def apply_multiband_compressor(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    """Apply a 3-band Linkwitz-style vocal dynamics compressor (Low <250Hz, Mid, High >3.5kHz)."""
    x = audio.astype(np.float64, copy=False)
    nyq = sample_rate * 0.5
    low_cut = min(250.0 / nyq, 0.45)
    high_cut = min(3500.0 / nyq, 0.85)
    if low_cut >= high_cut:
        return audio.astype(np.float32)

    sos_low = signal.butter(2, low_cut, btype="low", output="sos")
    sos_mid = signal.butter(2, [low_cut, high_cut], btype="bandpass", output="sos")
    sos_high = signal.butter(2, high_cut, btype="high", output="sos")

    axis = 0
    low = signal.sosfilt(sos_low, x, axis=axis)
    mid = signal.sosfilt(sos_mid, x, axis=axis)
    high = signal.sosfilt(sos_high, x, axis=axis)

    win = min(x.shape[0], max(1, int(0.020 * sample_rate)))
    kernel = np.ones(win, dtype=np.float64) / win

    def _compress_band(band: np.ndarray, threshold_db: float, ratio: float, makeup_db: float) -> np.ndarray:
        mono_sq = np.mean(band ** 2, axis=1) if band.ndim > 1 else band ** 2
        env = np.sqrt(np.convolve(mono_sq, kernel, mode="same") + 1e-12)
        env_db = 20.0 * np.log10(env + 1e-9)
        over_db = np.maximum(0.0, env_db - threshold_db)
        gain_db = -over_db * (1.0 - 1.0 / ratio) + makeup_db
        gain = 10.0 ** (gain_db / 20.0)
        return band * (gain[:, None] if band.ndim > 1 else gain)

    out = (
        _compress_band(low, -22.0, 2.5, 1.0)
        + _compress_band(mid, -20.0, 3.0, 1.5)
        + _compress_band(high, -24.0, 2.2, 1.0)
    )
    return np.clip(out, -0.99, 0.99).astype(np.float32)


def apply_spatial_audio(
    audio: np.ndarray,
    sample_rate: int,
    spatial_mode: SpatialMode,
    phase_offset_s: float = 0.0,
) -> np.ndarray:
    """Apply phase-safe spatial rendering while preserving vocal intelligibility."""
    if spatial_mode == "stereo":
        return audio.astype(np.float32, copy=False)

    x = audio.astype(np.float32, copy=False)
    if x.ndim == 1:
        stereo = np.stack([x, x], axis=1)
    elif x.shape[1] == 1:
        stereo = np.repeat(x, 2, axis=1)
    else:
        stereo = x[:, :2].copy()

    n = stereo.shape[0]
    t = (np.arange(n, dtype=np.float32) / float(sample_rate)) + np.float32(phase_offset_s)

    if spatial_mode == "orbit":
        # Gentle 0.18 Hz orbital azimuth motion keeping center vocal anchored (>= 0.65 gain)
        pan = 0.28 * np.sin(2.0 * np.pi * 0.18 * t)
        left_gain = np.sqrt(0.5 * (1.0 - pan)) * 1.12
        right_gain = np.sqrt(0.5 * (1.0 + pan)) * 1.12
        stereo[:, 0] *= left_gain
        stereo[:, 1] *= right_gain
    elif spatial_mode == "surround_7_1":
        # Mid-side width expansion + subtle 11ms Haas ambience for virtualized 7.1 stage
        mid = 0.5 * (stereo[:, 0] + stereo[:, 1])
        side = 0.5 * (stereo[:, 0] - stereo[:, 1])
        delay = max(1, int(0.011 * sample_rate))
        delayed = np.zeros_like(mid)
        if n > delay:
            delayed[delay:] = mid[:-delay] * 0.14
        wide_side = side * 1.35 + delayed
        stereo[:, 0] = mid + wide_side * 0.65
        stereo[:, 1] = mid - wide_side * 0.65
    elif spatial_mode == "binaural_studio":
        # Subtle cross-feed room micro-delay (0.45ms ITD) simulating near-field studio monitors
        itd = max(1, int(0.00045 * sample_rate))
        l_cross = np.zeros_like(stereo[:, 0])
        r_cross = np.zeros_like(stereo[:, 1])
        if n > itd:
            l_cross[itd:] = stereo[:-itd, 1] * 0.16
            r_cross[itd:] = stereo[:-itd, 0] * 0.16
        stereo[:, 0] = stereo[:, 0] * 0.92 + l_cross
        stereo[:, 1] = stereo[:, 1] * 0.92 + r_cross

    return np.clip(stereo, -0.99, 0.99).astype(np.float32)


def compute_eq_frequency_response(
    bands: Sequence[EQBandConfig],
    sample_rate: int = 48000,
    num_points: int = 128,
) -> list[dict[str, float]]:
    """Compute magnitude response curve (Hz -> dB) for UI visualization."""
    freqs = np.geomspace(20.0, 20000.0, num_points)
    sos = build_eq_sos(bands, sample_rate)
    if sos is None:
        return [{"freq_hz": round(float(f), 1), "gain_db": 0.0} for f in freqs]

    _, h = signal.sosfreqz(sos, worN=freqs, fs=sample_rate)
    mag_db = 20.0 * np.log10(np.maximum(np.abs(h), 1e-6))
    return [
        {"freq_hz": round(float(f), 1), "gain_db": round(float(g), 2)}
        for f, g in zip(freqs, mag_db)
    ]
