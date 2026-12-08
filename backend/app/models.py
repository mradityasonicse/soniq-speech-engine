"""Pydantic schemas for SONIQ Speech Enhancement & Device Control Plane."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

DefectClass = Literal[
    "close_mic_noise",
    "reverberant_room",
    "band_limited_muffled",
    "mixed_environment",
    "clean",
]

RoutingMode = Literal[
    "auto",
    "neural_mask",
    "restoration_bwe",
    "dual_stage",
    "dsp_wiener",
    "bypass",
]

FilterType = Literal[
    "peaking",
    "low_shelf",
    "high_shelf",
    "low_pass",
    "high_pass",
]

EQPresetName = Literal[
    "harman_over_ear",
    "harman_in_ear",
    "broadcast_voice",
    "flat",
    "custom",
]

SpatialMode = Literal[
    "stereo",
    "orbit",
    "surround_7_1",
    "binaural_studio",
]


class EQBandConfig(BaseModel):
    """Single parametric equalizer biquad filter band."""

    index: int = Field(ge=0, le=23)
    filter_type: FilterType = "peaking"
    freq_hz: float = Field(ge=20.0, le=20000.0)
    gain_db: float = Field(default=0.0, ge=-18.0, le=18.0)
    q: float = Field(default=1.41, ge=0.1, le=18.0)
    enabled: bool = True


class EnhancementConfig(BaseModel):
    """Unified configuration for file processing and live device enhancement."""

    mode: RoutingMode = "auto"
    alpha_blend: float = Field(default=0.80, ge=0.10, le=1.00)
    volume_boost_db: float = Field(default=12.0, ge=0.0, le=30.0)
    maximizer_intensity: float = Field(default=0.65, ge=0.0, le=1.0)
    bass_punch_db: float = Field(default=3.0, ge=0.0, le=12.0)
    clarity_boost_db: float = Field(default=3.0, ge=0.0, le=12.0)
    target_lufs: float = Field(default=-16.0, ge=-24.0, le=-6.0)
    true_peak_limit_dbtp: float = Field(default=-1.0, ge=-6.0, le=-0.1)
    normalize_loudness: bool = True
    eq_preset: EQPresetName = "broadcast_voice"
    eq_bands: list[EQBandConfig] = Field(default_factory=list)
    multiband_comp_enabled: bool = True
    spatial_mode: SpatialMode = "stereo"
    sample_rate: int = Field(default=48000, ge=16000, le=96000)


class WindowsAppSession(BaseModel):
    """Per-application Windows audio mixer session."""

    pid: int
    name: str
    volume_pct: int = Field(ge=0, le=100)
    muted: bool


class WindowsVolumeState(BaseModel):
    """Live Windows master endpoint volume, active sessions, and virtual cable/APO status."""

    master_device_name: str
    master_volume_pct: int = Field(ge=0, le=100)
    master_muted: bool
    equalizer_apo_installed: bool
    fxsound_installed: bool
    vbcable_installed: bool = False
    vbcable_capture_index: int | None = None
    speaker_output_index: int | None = None
    sessions: list[WindowsAppSession] = Field(default_factory=list)


class MasterVolumeUpdate(BaseModel):
    """Update Windows master volume or mute state."""

    volume_pct: int | None = Field(default=None, ge=0, le=100)
    muted: bool | None = None


class SessionVolumeUpdate(BaseModel):
    """Update a single Windows app audio session volume or mute state."""

    pid: int
    volume_pct: int | None = Field(default=None, ge=0, le=100)
    muted: bool | None = None


class AcousticAuditResult(BaseModel):
    """Diagnostic acoustic audit output from Step 1 of the decision pipeline."""

    sample_rate: int
    channels: int
    duration_s: float
    has_video: bool = False
    video_codec: str | None = None
    snr_db: float
    rt60_est_s: float
    bandwidth_cutoff_khz: float
    integrated_lufs: float
    true_peak_dbtp: float
    defect_class: DefectClass
    recommended_mode: Literal[
        "neural_mask",
        "restoration_bwe",
        "dual_stage",
        "bypass",
    ]
    recommended_alpha: float
    rationale: str
    warnings: list[str] = Field(default_factory=list)


class EnhanceJobResult(BaseModel):
    """Full processing report including RTF and bit-exact video verification."""

    job_id: str
    input_filename: str
    output_filename: str
    download_url: str
    audit: AcousticAuditResult
    applied_mode: str
    applied_alpha: float
    processing_time_s: float
    rtf: float
    speed_x_rt: float
    before_lufs: float
    after_lufs: float
    after_true_peak_dbtp: float
    before_bandwidth_khz: float
    after_bandwidth_khz: float
    video_stream_copied: bool = False
    video_sha256_before: str | None = None
    video_sha256_after: str | None = None
    video_bit_exact_verified: bool = False


class AudioDeviceInfo(BaseModel):
    """Host audio device descriptor."""

    index: int
    name: str
    hostapi: str
    max_input_channels: int
    max_output_channels: int
    default_samplerate: float
    is_default_input: bool = False
    is_default_output: bool = False


class LiveEngineStartRequest(BaseModel):
    """Request payload to start real-time device audio enhancement."""

    input_device_index: int | None = None
    output_device_index: int | None = None
    sample_rate: int = Field(default=48000, ge=16000, le=96000)
    block_size: int = Field(default=512, ge=128, le=4096)
    ring_buffer_blocks: int = Field(default=16, ge=4, le=64)
    config: EnhancementConfig = Field(default_factory=EnhancementConfig)


class LiveEngineStatus(BaseModel):
    """Live telemetry from the Windows audio enhancement ring-buffer engine."""

    running: bool
    input_device: str | None = None
    output_device: str | None = None
    hostapi: str | None = None
    sample_rate: int = 48000
    block_size: int = 512
    ring_buffer_capacity_frames: int = 8192
    latency_ms: float = 0.0
    rtf: float = 0.0
    input_dbfs: float = -90.0
    output_dbfs: float = -90.0
    short_lufs: float = -70.0
    underruns: int = 0
    overruns: int = 0
    frames_processed: int = 0
    last_error: str | None = None
    config: EnhancementConfig = Field(default_factory=EnhancementConfig)


class BenchmarkEntry(BaseModel):
    """Single row of the objective benchmark comparison."""

    engine_name: str
    category: str
    scenario: str
    rtf: float
    speed_x_rt: float
    estoi: float
    snr_delta_db: float
    bandwidth_khz: float
    integrated_lufs: float
    true_peak_dbtp: float


class BenchmarkRunResponse(BaseModel):
    """Complete benchmark suite output."""

    sample_rate: int
    clip_duration_s: float
    video_bit_exact_passed: bool
    video_sha256: str
    entries: list[BenchmarkEntry]
