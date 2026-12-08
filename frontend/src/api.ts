import type {
  AcousticAuditResult,
  AudioDeviceInfo,
  BenchmarkRunResponse,
  EQBandConfig,
  EQPresetName,
  EQResponsePoint,
  EnhanceJobResult,
  EnhancementConfig,
  LiveEngineStatus,
  WindowsVolumeState,
} from './types';

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => requestJson<{ status: string; engine: string }>('/api/v1/health'),
  listDevices: () => requestJson<AudioDeviceInfo[]>('/api/v1/devices'),
  liveStatus: () => requestJson<LiveEngineStatus>('/api/v1/live/status'),
  startLive: (payload: {
    input_device_index: number | null;
    output_device_index: number | null;
    sample_rate: number;
    block_size: number;
    ring_buffer_blocks: number;
    config: EnhancementConfig;
  }) =>
    requestJson<LiveEngineStatus>('/api/v1/live/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  stopLive: () => requestJson<LiveEngineStatus>('/api/v1/live/stop', { method: 'POST' }),
  updateLiveConfig: (config: EnhancementConfig) =>
    requestJson<LiveEngineStatus>('/api/v1/live/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(config),
    }),
  getEqPreset: (preset: EQPresetName) =>
    requestJson<EQBandConfig[]>(`/api/v1/eq/presets/${preset}`),
  getEqResponse: (bands: EQBandConfig[], sampleRate = 48000) =>
    requestJson<EQResponsePoint[]>(`/api/v1/eq/response?sample_rate=${sampleRate}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(bands),
    }),
  auditMedia: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return requestJson<AcousticAuditResult>('/api/v1/audit', { method: 'POST', body: fd });
  },
  enhanceMedia: (file: File, config: EnhancementConfig) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('config_json', JSON.stringify(config));
    return requestJson<EnhanceJobResult>('/api/v1/enhance', { method: 'POST', body: fd });
  },
  runBenchmarks: () =>
    requestJson<BenchmarkRunResponse>('/api/v1/benchmarks/run', { method: 'POST' }),
  getWindowsVolume: () => requestJson<WindowsVolumeState>('/api/v1/windows/volume'),
  setMasterVolume: (payload: { volume_pct?: number; muted?: boolean }) =>
    requestJson<WindowsVolumeState>('/api/v1/windows/volume/master', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  setSessionVolume: (payload: { pid: number; volume_pct?: number; muted?: boolean }) =>
    requestJson<WindowsVolumeState>('/api/v1/windows/volume/session', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  syncApo: (config: EnhancementConfig) =>
    requestJson<{ synced: boolean; detail: string }>('/api/v1/windows/apo/sync', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(config),
    }),
  setupVbCable: () =>
    requestJson<{ status: string; installer: string }>('/api/v1/windows/vbcable/setup', {
      method: 'POST',
    }),
  startSystemBoost: (config: EnhancementConfig) =>
    requestJson<LiveEngineStatus>('/api/v1/live/system-boost/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(config),
    }),
};
