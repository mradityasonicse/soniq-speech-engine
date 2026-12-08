export type DefectClass =
  | 'close_mic_noise'
  | 'reverberant_room'
  | 'band_limited_muffled'
  | 'mixed_environment'
  | 'clean';

export type RoutingMode =
  | 'auto'
  | 'neural_mask'
  | 'restoration_bwe'
  | 'dual_stage'
  | 'dsp_wiener'
  | 'bypass';

export type FilterType =
  | 'peaking'
  | 'low_shelf'
  | 'high_shelf'
  | 'low_pass'
  | 'high_pass';

export type EQPresetName =
  | 'harman_over_ear'
  | 'harman_in_ear'
  | 'broadcast_voice'
  | 'flat'
  | 'custom';

export type SpatialMode =
  | 'stereo'
  | 'orbit'
  | 'surround_7_1'
  | 'binaural_studio';

export interface EQBandConfig {
  index: number;
  filter_type: FilterType;
  freq_hz: number;
  gain_db: number;
  q: number;
  enabled: boolean;
}

export interface EnhancementConfig {
  mode: RoutingMode;
  alpha_blend: number;
  volume_boost_db: number;
  maximizer_intensity: number;
  bass_punch_db: number;
  clarity_boost_db: number;
  target_lufs: number;
  true_peak_limit_dbtp: number;
  normalize_loudness: boolean;
  eq_preset: EQPresetName;
  eq_bands: EQBandConfig[];
  multiband_comp_enabled: boolean;
  spatial_mode: SpatialMode;
  sample_rate: number;
}

export interface WindowsAppSession {
  pid: number;
  name: string;
  volume_pct: number;
  muted: boolean;
}

export interface WindowsVolumeState {
  master_device_name: string;
  master_volume_pct: number;
  master_muted: boolean;
  equalizer_apo_installed: boolean;
  fxsound_installed: boolean;
  vbcable_installed: boolean;
  vbcable_capture_index: number | null;
  speaker_output_index: number | null;
  sessions: WindowsAppSession[];
}

export interface AcousticAuditResult {
  sample_rate: number;
  channels: number;
  duration_s: number;
  has_video: boolean;
  video_codec: string | null;
  snr_db: number;
  rt60_est_s: number;
  bandwidth_cutoff_khz: number;
  integrated_lufs: number;
  true_peak_dbtp: number;
  defect_class: DefectClass;
  recommended_mode: RoutingMode;
  recommended_alpha: number;
  rationale: string;
  warnings: string[];
}

export interface EnhanceJobResult {
  job_id: string;
  input_filename: string;
  output_filename: string;
  download_url: string;
  audit: AcousticAuditResult;
  applied_mode: string;
  applied_alpha: number;
  processing_time_s: number;
  rtf: number;
  speed_x_rt: number;
  before_lufs: number;
  after_lufs: number;
  after_true_peak_dbtp: number;
  before_bandwidth_khz: number;
  after_bandwidth_khz: number;
  video_stream_copied: boolean;
  video_sha256_before: string | null;
  video_sha256_after: string | null;
  video_bit_exact_verified: boolean;
}

export interface AudioDeviceInfo {
  index: number;
  name: string;
  hostapi: string;
  max_input_channels: number;
  max_output_channels: number;
  default_samplerate: number;
  is_default_input: boolean;
  is_default_output: boolean;
}

export interface LiveEngineStatus {
  running: boolean;
  input_device: string | null;
  output_device: string | null;
  hostapi: string | null;
  sample_rate: number;
  block_size: number;
  ring_buffer_capacity_frames: number;
  latency_ms: number;
  rtf: number;
  input_dbfs: number;
  output_dbfs: number;
  short_lufs: number;
  underruns: number;
  overruns: number;
  frames_processed: number;
  last_error: string | null;
  config: EnhancementConfig;
}

export interface BenchmarkEntry {
  engine_name: string;
  category: string;
  scenario: string;
  rtf: number;
  speed_x_rt: number;
  estoi: number;
  snr_delta_db: number;
  bandwidth_khz: number;
  integrated_lufs: number;
  true_peak_dbtp: number;
}

export interface BenchmarkRunResponse {
  sample_rate: number;
  clip_duration_s: number;
  video_bit_exact_passed: boolean;
  video_sha256: string;
  entries: BenchmarkEntry[];
}

export interface EQResponsePoint {
  freq_hz: number;
  gain_db: number;
}
