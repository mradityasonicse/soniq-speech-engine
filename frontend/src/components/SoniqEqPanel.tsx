import { Plus, RotateCcw, Sliders } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../api';
import type {
  EQBandConfig,
  EQPresetName,
  EQResponsePoint,
  EnhancementConfig,
  FilterType,
  SpatialMode,
} from '../types';

interface Props {
  config: EnhancementConfig;
  onChangeConfig: (next: EnhancementConfig) => void;
}

const PRESETS: { id: EQPresetName; label: string }[] = [
  { id: 'broadcast_voice', label: 'Broadcast Voice' },
  { id: 'harman_over_ear', label: 'Harman 2018 Over-Ear' },
  { id: 'harman_in_ear', label: 'Harman 2018 In-Ear' },
  { id: 'flat', label: 'Flat 10-Band' },
];

const SPATIAL_MODES: { id: SpatialMode; label: string }[] = [
  { id: 'stereo', label: 'Stereo Reference' },
  { id: 'binaural_studio', label: 'Binaural Studio' },
  { id: 'surround_7_1', label: 'Surround 7.1' },
  { id: 'orbit', label: 'Orbit Motion' },
];

export function SoniqEqPanel({ config, onChangeConfig }: Props) {
  const [curve, setCurve] = useState<EQResponsePoint[]>([]);

  useEffect(() => {
    if (config.eq_bands.length === 0) {
      void api.getEqPreset(config.eq_preset).then((bands) => {
        onChangeConfig({ ...config, eq_bands: bands });
      });
    }
  }, [config.eq_preset, config.eq_bands.length]);

  useEffect(() => {
    if (config.eq_bands.length === 0) return;
    void api.getEqResponse(config.eq_bands, config.sample_rate).then(setCurve).catch(() => {});
  }, [config.eq_bands, config.sample_rate]);

  async function selectPreset(preset: EQPresetName) {
    const bands = await api.getEqPreset(preset);
    onChangeConfig({ ...config, eq_preset: preset, eq_bands: bands });
  }

  function updateBand(idx: number, patch: Partial<EQBandConfig>) {
    const next = config.eq_bands.map((b, i) => (i === idx ? { ...b, ...patch } : b));
    onChangeConfig({ ...config, eq_preset: 'custom', eq_bands: next });
  }

  function addBand() {
    if (config.eq_bands.length >= 24) return;
    const nextIdx = config.eq_bands.length;
    const added: EQBandConfig = {
      index: nextIdx,
      filter_type: 'peaking',
      freq_hz: 1200,
      gain_db: 0,
      q: 1.41,
      enabled: true,
    };
    onChangeConfig({
      ...config,
      eq_preset: 'custom',
      eq_bands: [...config.eq_bands, added],
    });
  }

  // Build SVG path for 20 Hz .. 20 kHz log scale (-15dB .. +15dB)
  const W = 720;
  const H = 170;
  const toX = (f: number) => {
    const minL = Math.log10(20);
    const maxL = Math.log10(20000);
    return ((Math.log10(Math.max(20, f)) - minL) / (maxL - minL)) * W;
  };
  const toY = (db: number) => H / 2 - (Math.max(-15, Math.min(15, db)) / 15) * (H * 0.42);
  const pathD =
    curve.length > 0
      ? curve
          .map((p, i) => `${i === 0 ? 'M' : 'L'} ${toX(p.freq_hz).toFixed(1)} ${toY(p.gain_db).toFixed(1)}`)
          .join(' ')
      : `M 0 ${H / 2} L ${W} ${H / 2}`;

  return (
    <div className="space-y-5">
      <div className="rounded-xl border border-[#222B38] bg-[#10141A] p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-semibold">
              <Sliders className="h-4 w-4 text-cyan-400" />
              SONIQ EQ &amp; Spatial Control Plane
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Up to 24 parametric biquad filters, AutoEq Harman target curves, 3-band dynamics, and ITU-R BS.1770-4 loudness normalization.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => void selectPreset(p.id)}
                className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                  config.eq_preset === p.id
                    ? 'border-cyan-500/60 bg-cyan-500/15 text-cyan-200'
                    : 'border-[#222B38] bg-[#090B0E] text-slate-300 hover:border-slate-700'
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>

        {/* SVG Frequency Response Plot */}
        <div className="mt-4 overflow-hidden rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
          <svg viewBox={`0 0 ${W} ${H}`} className="h-44 w-full">
            {[-12, -6, 0, 6, 12].map((db) => (
              <g key={db}>
                <line
                  x1={0}
                  y1={toY(db)}
                  x2={W}
                  y2={toY(db)}
                  stroke={db === 0 ? '#334155' : '#1E293B'}
                  strokeDasharray={db === 0 ? undefined : '3 4'}
                  strokeWidth={1}
                />
                <text x={6} y={toY(db) - 3} fill="#64748B" fontSize="10" fontFamily="JetBrains Mono">
                  {db > 0 ? `+${db}` : db} dB
                </text>
              </g>
            ))}
            {[50, 100, 250, 500, 1000, 2000, 4000, 8000, 16000].map((f) => (
              <g key={f}>
                <line x1={toX(f)} y1={0} x2={toX(f)} y2={H} stroke="#17202E" strokeWidth={1} />
                <text
                  x={toX(f)}
                  y={H - 4}
                  textAnchor="middle"
                  fill="#64748B"
                  fontSize="10"
                  fontFamily="JetBrains Mono"
                >
                  {f >= 1000 ? `${f / 1000}k` : f}
                </text>
              </g>
            ))}
            <path d={pathD} fill="none" stroke="#22D3EE" strokeWidth={2.2} />
          </svg>
        </div>

        {/* Controls Bar: Dynamics, Spatial, LUFS */}
        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          <label className="flex items-center justify-between rounded-lg border border-[#222B38] bg-[#090B0E] px-3.5 py-2.5 text-xs">
            <span className="text-slate-300">3-Band Multiband Comp</span>
            <input
              type="checkbox"
              checked={config.multiband_comp_enabled}
              onChange={(e) =>
                onChangeConfig({ ...config, multiband_comp_enabled: e.target.checked })
              }
              className="h-4 w-4 rounded"
            />
          </label>

          <label className="flex items-center justify-between gap-2 rounded-lg border border-[#222B38] bg-[#090B0E] px-3.5 py-2 text-xs">
            <span className="text-slate-400">Spatial Mode</span>
            <select
              value={config.spatial_mode}
              onChange={(e) =>
                onChangeConfig({ ...config, spatial_mode: e.target.value as SpatialMode })
              }
              className="rounded border border-[#222B38] bg-[#10141A] px-2 py-1 text-xs text-slate-200"
            >
              {SPATIAL_MODES.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
            </select>
          </label>

          <div className="rounded-lg border border-[#222B38] bg-[#090B0E] px-3.5 py-2 text-xs">
            <div className="flex justify-between">
              <span className="text-slate-400">Target LUFS (BS.1770-4)</span>
              <span className="font-mono-tech text-emerald-300">{config.target_lufs.toFixed(1)} LUFS</span>
            </div>
            <input
              type="range"
              min={-23}
              max={-11}
              step={0.5}
              value={config.target_lufs}
              onChange={(e) =>
                onChangeConfig({ ...config, target_lufs: Number(e.target.value) })
              }
              className="mt-1 w-full"
            />
          </div>
        </div>
      </div>

      {/* Parametric Band Editor */}
      <div className="rounded-xl border border-[#222B38] bg-[#10141A] p-5">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-sm font-semibold">
            Parametric Biquad Bands ({config.eq_bands.length}/24)
          </h3>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => void selectPreset('flat')}
              className="inline-flex items-center gap-1 rounded-lg border border-[#222B38] bg-[#090B0E] px-2.5 py-1 text-xs text-slate-300 hover:border-slate-700"
            >
              <RotateCcw className="h-3.5 w-3.5" /> Reset
            </button>
            <button
              type="button"
              onClick={addBand}
              disabled={config.eq_bands.length >= 24}
              className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-2.5 py-1 text-xs text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-40"
            >
              <Plus className="h-3.5 w-3.5" /> Add Band
            </button>
          </div>
        </div>

        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
          {config.eq_bands.map((b, idx) => (
            <div
              key={`${idx}-${b.freq_hz}`}
              className="space-y-2 rounded-lg border border-[#222B38] bg-[#090B0E] p-3 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <select
                  value={b.filter_type}
                  onChange={(e) =>
                    updateBand(idx, { filter_type: e.target.value as FilterType })
                  }
                  className="rounded border border-[#222B38] bg-[#10141A] px-1.5 py-0.5 text-[11px] text-slate-200"
                >
                  <option value="peaking">Peaking</option>
                  <option value="low_shelf">Low Shelf</option>
                  <option value="high_shelf">High Shelf</option>
                  <option value="high_pass">High Pass</option>
                  <option value="low_pass">Low Pass</option>
                </select>
                <label className="flex items-center gap-1.5 text-[11px] text-slate-400">
                  <input
                    type="checkbox"
                    checked={b.enabled}
                    onChange={(e) => updateBand(idx, { enabled: e.target.checked })}
                  />
                  On
                </label>
              </div>

              <div className="grid grid-cols-3 gap-2 font-mono-tech text-[11px]">
                <label>
                  <span className="text-slate-500">Hz</span>
                  <input
                    type="number"
                    min={20}
                    max={20000}
                    value={Math.round(b.freq_hz)}
                    onChange={(e) => updateBand(idx, { freq_hz: Number(e.target.value) })}
                    className="mt-0.5 w-full rounded border border-[#222B38] bg-[#10141A] px-1.5 py-1 text-slate-100"
                  />
                </label>
                <label>
                  <span className="text-slate-500">Gain</span>
                  <input
                    type="number"
                    min={-15}
                    max={15}
                    step={0.5}
                    value={b.gain_db}
                    onChange={(e) => updateBand(idx, { gain_db: Number(e.target.value) })}
                    className="mt-0.5 w-full rounded border border-[#222B38] bg-[#10141A] px-1.5 py-1 text-cyan-300"
                  />
                </label>
                <label>
                  <span className="text-slate-500">Q</span>
                  <input
                    type="number"
                    min={0.2}
                    max={12}
                    step={0.1}
                    value={b.q}
                    onChange={(e) => updateBand(idx, { q: Number(e.target.value) })}
                    className="mt-0.5 w-full rounded border border-[#222B38] bg-[#10141A] px-1.5 py-1 text-slate-100"
                  />
                </label>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
