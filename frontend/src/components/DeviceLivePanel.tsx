import { Activity, AlertTriangle, Mic, Play, Square, Volume2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../api';
import type { AudioDeviceInfo, EnhancementConfig, LiveEngineStatus, RoutingMode } from '../types';

interface Props {
  config: EnhancementConfig;
  onChangeConfig: (next: EnhancementConfig) => void;
}

const MODE_LABELS: { value: RoutingMode; label: string; desc: string }[] = [
  { value: 'auto', label: 'Auto Diagnostic', desc: 'Routes via acoustic audit' },
  { value: 'neural_mask', label: 'Non-Generative Mask', desc: 'Formant lock + 80% blend' },
  { value: 'restoration_bwe', label: 'Dereverb + BWE', desc: 'RT60 suppression & highs' },
  { value: 'dual_stage', label: 'Dual-Stage Hybrid', desc: 'Dereverb + mask polish' },
  { value: 'bypass', label: 'Bypass', desc: 'Raw passthrough' },
];

export function DeviceLivePanel({ config, onChangeConfig }: Props) {
  const [devices, setDevices] = useState<AudioDeviceInfo[]>([]);
  const [inIdx, setInIdx] = useState<number | null>(null);
  const [outIdx, setOutIdx] = useState<number | null>(null);
  const [blockSize, setBlockSize] = useState<number>(512);
  const [ringBlocks, setRingBlocks] = useState<number>(16);
  const [status, setStatus] = useState<LiveEngineStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void api
      .listDevices()
      .then((list) => {
        setDevices(list);
        const defIn = list.find((d) => d.is_default_input && d.max_input_channels > 0);
        const defOut = list.find((d) => d.is_default_output && d.max_output_channels > 0);
        if (defIn) setInIdx(defIn.index);
        if (defOut) setOutIdx(defOut.index);
      })
      .catch((err) => setError(String(err)));

    void api.liveStatus().then(setStatus).catch(() => {});
  }, []);

  useEffect(() => {
    if (!status?.running) return;
    const timer = window.setInterval(() => {
      void api.liveStatus().then(setStatus).catch(() => {});
    }, 500);
    return () => window.clearInterval(timer);
  }, [status?.running]);

  useEffect(() => {
    if (!status?.running) return;
    void api.updateLiveConfig(config).then(setStatus).catch(() => {});
  }, [config, status?.running]);

  const inputs = devices.filter((d) => d.max_input_channels > 0);
  const outputs = devices.filter((d) => d.max_output_channels > 0);

  const selectedIn = inputs.find((d) => d.index === inIdx);
  const selectedOut = outputs.find((d) => d.index === outIdx);
  const srMismatch =
    selectedIn &&
    selectedOut &&
    Math.round(selectedIn.default_samplerate) !== Math.round(selectedOut.default_samplerate);

  async function toggleLive() {
    setError(null);
    setBusy(true);
    try {
      if (status?.running) {
        const next = await api.stopLive();
        setStatus(next);
      } else {
        const next = await api.startLive({
          input_device_index: inIdx,
          output_device_index: outIdx,
          sample_rate: config.sample_rate,
          block_size: blockSize,
          ring_buffer_blocks: ringBlocks,
          config,
        });
        setStatus(next);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const meterPct = (db: number) => Math.max(0, Math.min(100, ((db + 70) / 70) * 100));

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[#222B38] bg-[#10141A] p-5">
        <div>
          <div className="flex items-center gap-2">
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                status?.running ? 'bg-emerald-400 shadow-[0_0_8px_#34d399]' : 'bg-slate-600'
              }`}
            />
            <h2 className="text-lg font-semibold tracking-tight">
              Windows Live Device Enhancer
            </h2>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Real-time circular ring-buffer audio engine with anti-aliased resampling, 80% WER-safe noise blend, and stateful SONIQ EQ.
          </p>
        </div>

        <button
          type="button"
          disabled={busy}
          onClick={() => void toggleLive()}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2.5 text-sm font-medium transition ${
            status?.running
              ? 'bg-rose-500/20 text-rose-300 border border-rose-500/40 hover:bg-rose-500/30'
              : 'bg-cyan-500 text-slate-950 hover:bg-cyan-400'
          } disabled:opacity-50`}
        >
          {status?.running ? <Square className="h-4 w-4" /> : <Play className="h-4 w-4" />}
          {status?.running ? 'Stop Live Engine' : 'Start Live Enhancement'}
        </button>
      </div>

      {error && (
        <div className="flex items-start gap-2.5 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <span>{error}</span>
        </div>
      )}

      {srMismatch && (
        <div className="flex items-start gap-2.5 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <span>
            Hardware sample-rate mismatch detected ({selectedIn?.default_samplerate} Hz in vs{' '}
            {selectedOut?.default_samplerate} Hz out). Polyphase anti-aliasing resampler is active at{' '}
            {config.sample_rate} Hz.
          </span>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-4 rounded-xl border border-[#222B38] bg-[#10141A] p-5">
          <h3 className="text-sm font-semibold text-slate-200">Hardware &amp; Ring Buffer</h3>

          <label className="block space-y-1.5">
            <span className="flex items-center gap-1.5 text-xs text-slate-400">
              <Mic className="h-3.5 w-3.5 text-cyan-400" /> Input Capture Device
            </span>
            <select
              value={inIdx ?? ''}
              onChange={(e) => setInIdx(Number(e.target.value))}
              disabled={status?.running}
              className="w-full rounded-lg border border-[#222B38] bg-[#090B0E] px-3 py-2 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
            >
              {inputs.map((d) => (
                <option key={d.index} value={d.index}>
                  [{d.hostapi}] {d.name} ({Math.round(d.default_samplerate)} Hz)
                </option>
              ))}
            </select>
          </label>

          <label className="block space-y-1.5">
            <span className="flex items-center gap-1.5 text-xs text-slate-400">
              <Volume2 className="h-3.5 w-3.5 text-emerald-400" /> Output Playback Device
            </span>
            <select
              value={outIdx ?? ''}
              onChange={(e) => setOutIdx(Number(e.target.value))}
              disabled={status?.running}
              className="w-full rounded-lg border border-[#222B38] bg-[#090B0E] px-3 py-2 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
            >
              {outputs.map((d) => (
                <option key={d.index} value={d.index}>
                  [{d.hostapi}] {d.name} ({Math.round(d.default_samplerate)} Hz)
                </option>
              ))}
            </select>
          </label>

          <div className="grid grid-cols-3 gap-3">
            <label className="block space-y-1">
              <span className="text-[11px] text-slate-400">Engine Rate</span>
              <select
                value={config.sample_rate}
                disabled={status?.running}
                onChange={(e) =>
                  onChangeConfig({ ...config, sample_rate: Number(e.target.value) })
                }
                className="font-mono-tech w-full rounded-lg border border-[#222B38] bg-[#090B0E] px-2.5 py-1.5 text-xs"
              >
                <option value={48000}>48000 Hz</option>
                <option value={44100}>44100 Hz</option>
                <option value={16000}>16000 Hz</option>
              </select>
            </label>

            <label className="block space-y-1">
              <span className="text-[11px] text-slate-400">Block Size</span>
              <select
                value={blockSize}
                disabled={status?.running}
                onChange={(e) => setBlockSize(Number(e.target.value))}
                className="font-mono-tech w-full rounded-lg border border-[#222B38] bg-[#090B0E] px-2.5 py-1.5 text-xs"
              >
                <option value={256}>256 smp</option>
                <option value={512}>512 smp</option>
                <option value={1024}>1024 smp</option>
              </select>
            </label>

            <label className="block space-y-1">
              <span className="text-[11px] text-slate-400">Ring Blocks</span>
              <select
                value={ringBlocks}
                disabled={status?.running}
                onChange={(e) => setRingBlocks(Number(e.target.value))}
                className="font-mono-tech w-full rounded-lg border border-[#222B38] bg-[#090B0E] px-2.5 py-1.5 text-xs"
              >
                <option value={8}>8x ring</option>
                <option value={16}>16x ring</option>
                <option value={32}>32x ring</option>
              </select>
            </label>
          </div>
        </div>

        <div className="space-y-4 rounded-xl border border-[#222B38] bg-[#10141A] p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-200">
              Speech Paradigm &amp; Alpha Blend
            </h3>
            <span className="font-mono-tech rounded border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 text-[11px] text-cyan-300">
              α = {Math.round(config.alpha_blend * 100)}%
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            {MODE_LABELS.map((m) => (
              <button
                key={m.value}
                type="button"
                onClick={() => onChangeConfig({ ...config, mode: m.value })}
                className={`rounded-lg border p-2.5 text-left transition ${
                  config.mode === m.value
                    ? 'border-cyan-500/60 bg-cyan-500/10 text-cyan-100'
                    : 'border-[#222B38] bg-[#090B0E] text-slate-300 hover:border-slate-700'
                }`}
              >
                <div className="text-xs font-medium">{m.label}</div>
                <div className="mt-0.5 text-[10px] text-slate-400">{m.desc}</div>
              </button>
            ))}
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <span className="text-slate-300">Suppression Strength Blend (α)</span>
              <span className="font-mono-tech text-[11px] text-slate-400">
                {config.alpha_blend <= 0.85
                  ? 'WER-Safe Range (≤85%)'
                  : 'Aggressive Gate (May clip consonants)'}
              </span>
            </div>
            <input
              type="range"
              min={0.1}
              max={1.0}
              step={0.05}
              value={config.alpha_blend}
              onChange={(e) =>
                onChangeConfig({ ...config, alpha_blend: Number(e.target.value) })
              }
              className="w-full"
            />
            <div className="flex justify-between font-mono-tech text-[10px] text-slate-500">
              <span>10% Light</span>
              <span className="text-cyan-400">80% Recommended</span>
              <span>100% Full</span>
            </div>
          </div>
        </div>
      </div>

      {/* Live Telemetry Bar */}
      <div className="rounded-xl border border-[#222B38] bg-[#10141A] p-5">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Activity className="h-4 w-4 text-cyan-400" />
            <span>Real-Time Signal &amp; Ring Buffer Telemetry</span>
          </div>
          <span className="font-mono-tech text-xs text-slate-400">
            Ring: {blockSize * ringBlocks} frames ({status?.hostapi ?? 'Standby'})
          </span>
        </div>

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
            <div className="flex justify-between text-xs text-slate-400">
              <span>Input Level</span>
              <span className="font-mono-tech text-slate-200">
                {(status?.input_dbfs ?? -90).toFixed(1)} dBFS
              </span>
            </div>
            <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-800">
              <div
                className="h-full bg-slate-400 transition-all"
                style={{ width: `${meterPct(status?.input_dbfs ?? -90)}%` }}
              />
            </div>
          </div>

          <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
            <div className="flex justify-between text-xs text-slate-400">
              <span>Enhanced Output</span>
              <span className="font-mono-tech text-emerald-300">
                {(status?.output_dbfs ?? -90).toFixed(1)} dBFS
              </span>
            </div>
            <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-800">
              <div
                className="h-full bg-emerald-400 transition-all"
                style={{ width: `${meterPct(status?.output_dbfs ?? -90)}%` }}
              />
            </div>
          </div>

          <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
            <div className="text-xs text-slate-400">Latency / RTF</div>
            <div className="font-mono-tech mt-1 text-base font-semibold text-cyan-300">
              {(status?.latency_ms ?? 0).toFixed(1)} ms{' '}
              <span className="text-xs font-normal text-slate-400">
                (RTF {(status?.rtf ?? 0).toFixed(3)})
              </span>
            </div>
          </div>

          <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
            <div className="text-xs text-slate-400">Buffer Integrity</div>
            <div className="font-mono-tech mt-1 text-base font-semibold text-slate-200">
              {status?.underruns ?? 0}{' '}
              <span className="text-xs font-normal text-slate-400">underruns</span> ·{' '}
              {status?.overruns ?? 0}{' '}
              <span className="text-xs font-normal text-slate-400">overruns</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
