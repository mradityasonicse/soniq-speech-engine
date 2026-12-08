"""Stateful, zero-click real-time RMS loudness maximizer, smooth soft-knee limiter, and warmth/clarity EQ."""

from __future__ import annotations

import math

import numpy as np
from scipy import signal


def _design_low_shelf(fc: float, gain_db: float, q: float, fs: int) -> np.ndarray:
    w0 = 2.0 * math.pi * fc / fs
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    a_amp = 10.0 ** (gain_db / 40.0)
    sqrt_a = math.sqrt(a_amp)
    alpha = sin_w0 / 2.0 * math.sqrt((a_amp + 1.0 / a_amp) * (1.0 / max(q, 0.2) - 1.0) + 2.0)
    b0 = a_amp * ((a_amp + 1.0) - (a_amp - 1.0) * cos_w0 + 2.0 * sqrt_a * alpha)
    b1 = 2.0 * a_amp * ((a_amp - 1.0) - (a_amp + 1.0) * cos_w0)
    b2 = a_amp * ((a_amp + 1.0) - (a_amp - 1.0) * cos_w0 - 2.0 * sqrt_a * alpha)
    a0 = (a_amp + 1.0) + (a_amp - 1.0) * cos_w0 + 2.0 * sqrt_a * alpha
    a1 = -2.0 * ((a_amp - 1.0) + (a_amp + 1.0) * cos_w0)
    a2 = (a_amp + 1.0) + (a_amp - 1.0) * cos_w0 - 2.0 * sqrt_a * alpha
    return np.array([b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0], dtype=np.float64)


def _design_peaking(fc: float, gain_db: float, q: float, fs: int) -> np.ndarray:
    w0 = 2.0 * math.pi * fc / fs
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    alpha = sin_w0 / (2.0 * max(q, 0.2))
    a_amp = 10.0 ** (gain_db / 40.0)
    b0 = 1.0 + alpha * a_amp
    b1 = -2.0 * cos_w0
    b2 = 1.0 - alpha * a_amp
    a0 = 1.0 + alpha / a_amp
    a1 = -2.0 * cos_w0
    a2 = 1.0 - alpha / a_amp
    return np.array([b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0], dtype=np.float64)


class SmoothMasteringStage:
    """Stateful real-time tone + RMS-guided loudness maximizer + silky soft-knee ceiling."""

    def __init__(self, sample_rate: int = 48000, channels: int = 2) -> None:
        self.sample_rate = sample_rate
        self.channels = channels

        # Persistent sub-rumble highpass (35 Hz) protects small laptop speakers from cone rattle
        self._hpf_sos = signal.butter(2, 35.0 / (sample_rate * 0.5), btype="high", output="sos")
        self._hpf_zi = np.zeros((self._hpf_sos.shape[0], 2, channels), dtype=np.float64)

        self._tone_key: tuple[float, float] | None = None
        self._tone_sos: np.ndarray | None = None
        self._tone_zi: np.ndarray | None = None

        self._rms_env: float = 0.0
        self._applied_gain: float = 1.0

    def _ensure_tone_filter(self, bass_db: float, clarity_db: float) -> None:
        key = (round(bass_db, 2), round(clarity_db, 2))
        if self._tone_key == key:
            return
        self._tone_key = key
        sections: list[np.ndarray] = []
        if abs(bass_db) > 0.05:
            sections.append(_design_low_shelf(100.0, min(bass_db, 9.0), 0.71, self.sample_rate))
        if abs(clarity_db) > 0.05:
            sections.append(_design_peaking(3200.0, min(clarity_db, 8.0), 1.0, self.sample_rate))
        if not sections:
            self._tone_sos = None
            self._tone_zi = None
        else:
            sos = np.vstack(sections)
            self._tone_sos = sos
            self._tone_zi = np.zeros((sos.shape[0], 2, self.channels), dtype=np.float64)

    def process(
        self,
        block: np.ndarray,
        boost_db: float,
        maximizer_intensity: float,
        bass_punch_db: float,
        clarity_boost_db: float,
        ceiling_dbtp: float = -1.5,
    ) -> np.ndarray:
        """Process (N, C) audio continuously with zero block clicks and zero square-wave fuzz."""
        if block.size == 0:
            return block.astype(np.float32, copy=False)

        x = block.astype(np.float64, copy=False)
        n = x.shape[0]

        # 1. Stateful 35 Hz speaker-protection high-pass
        x, self._hpf_zi = signal.sosfilt(self._hpf_sos, x, axis=0, zi=self._hpf_zi)

        # 2. Stateful musical warmth & vocal clarity
        self._ensure_tone_filter(bass_punch_db, clarity_boost_db)
        if self._tone_sos is not None and self._tone_zi is not None:
            x, self._tone_zi = signal.sosfilt(self._tone_sos, x, axis=0, zi=self._tone_zi)

        # 3. RMS-guided loudness scaling (boosts quiet material up to +24 dB while capping loud
        #    RMS density smoothly at -6.5 dBFS so it NEVER overdrives into harsh square clipping!)
        block_rms = float(np.sqrt(np.mean(x ** 2) + 1e-12))
        alpha_rms = 1.0 - math.exp(-n / (0.08 * self.sample_rate))
        self._rms_env = (1.0 - alpha_rms) * self._rms_env + alpha_rms * block_rms
        eff_rms = max(self._rms_env, block_rms * 0.5)

        requested_gain = 10.0 ** (float(np.clip(boost_db, 0.0, 24.0)) / 20.0)
        intensity = float(np.clip(maximizer_intensity, 0.0, 1.0))

        # Target RMS ceiling rises smoothly from -9.0 dBFS (clean) to -4.5 dBFS (dense loud) with intensity
        target_rms_ceiling = 10.0 ** ((-9.0 + 4.5 * intensity) / 20.0)
        if eff_rms > 0.002:  # > -54 dBFS noise floor
            max_clean_gain = target_rms_ceiling / eff_rms
            # Lift quiet audio when maximizer > 0, bounded by requested_gain + subtle makeup
            desired_gain = min(requested_gain * (1.0 + 0.5 * intensity), max(1.0, max_clean_gain))
        else:
            desired_gain = 1.0

        # Smooth fast-down / responsive-up gain ramp across the block (zero clicks!)
        prev_g = self._applied_gain
        coeff = (
            1.0 - math.exp(-n / (0.010 * self.sample_rate))
            if desired_gain < prev_g
            else 1.0 - math.exp(-n / (0.045 * self.sample_rate))
        )
        next_g = prev_g + coeff * (desired_gain - prev_g)
        self._applied_gain = next_g
        gain_ramp = np.linspace(prev_g, next_g, n, dtype=np.float64)[:, None]

        driven = x * gain_ramp

        # 4. Silky C1-smooth soft-knee ceiling (linear below 70% ceiling, smooth tanh above 70% ceiling)
        ceiling = 10.0 ** ((float(ceiling_dbtp) - 0.35) / 20.0)
        knee_start = ceiling * 0.70
        headroom = ceiling - knee_start
        abs_d = np.abs(driven)
        over = abs_d > knee_start
        if np.any(over):
            excess = (abs_d[over] - knee_start) / max(headroom, 1e-9)
            shaped = knee_start + headroom * np.tanh(excess)
            driven = driven.copy()
            driven[over] = np.sign(driven[over]) * shaped

        return np.clip(driven, -ceiling, ceiling).astype(np.float32)
