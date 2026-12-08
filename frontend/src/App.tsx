import { Activity, AlertTriangle, BarChart3, Film, Power, Radio, Sliders, Volume2, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from './api';
import { BenchmarkLabPanel } from './components/BenchmarkLabPanel';
import { DeviceLivePanel } from './components/DeviceLivePanel';
import { MediaPipelinePanel } from './components/MediaPipelinePanel';
import { SoniqEqPanel } from './components/SoniqEqPanel';
import { VolumeBoosterPanel } from './components/VolumeBoosterPanel';
import type { EnhancementConfig, LiveEngineStatus } from './types';

type TabId = 'volume' | 'live' | 'eq' | 'media' | 'benchmarks';

const INITIAL_CONFIG: EnhancementConfig = {
  mode: 'auto',
  alpha_blend: 0.8,
  volume_boost_db: 9.0,
  maximizer_intensity: 0.55,
  bass_punch_db: 2.5,
  clarity_boost_db: 2.0,
  target_lufs: -16.0,
  true_peak_limit_dbtp: -1.5,
  normalize_loudness: true,
  eq_preset: 'flat',
  eq_bands: [],
  multiband_comp_enabled: false,
  spatial_mode: 'stereo',
  sample_rate: 48000,
};

export function App() {
  const [tab, setTab] = useState<TabId>('volume');
  const [config, setConfig] = useState<EnhancementConfig>(INITIAL_CONFIG);
  const [backendOk, setBackendOk] = useState<boolean | null>(null);
  const [liveStatus, setLiveStatus] = useState<LiveEngineStatus | null>(null);
  const [toggling, setToggling] = useState(false);
  const [headerError, setHeaderError] = useState<string | null>(null);

  useEffect(() => {
    void api
      .health()
      .then(() => setBackendOk(true))
      .catch(() => setBackendOk(false));

    const syncLive = () => {
      void api
        .liveStatus()
        .then((st) => {
          setLiveStatus(st);
          setBackendOk(true);
        })
        .catch(() => {});
    };

    void api
      .liveStatus()
      .then((st) => {
        setLiveStatus(st);
        if (st.running && st.config) {
          setConfig(st.config);
        }
      })
      .catch(() => {});

    const timer = window.setInterval(syncLive, 1500);
    return () => window.clearInterval(timer);
  }, []);

  async function toggleMasterBoost() {
    setToggling(true);
    setHeaderError(null);
    try {
      if (liveStatus?.running) {
        const next = await api.stopLive();
        setLiveStatus(next);
      } else {
        const next = await api.startSystemBoost({ ...config, mode: 'bypass' });
        setLiveStatus(next);
      }
    } catch (err) {
      setHeaderError(err instanceof Error ? err.message : String(err));
      setTab('volume');
    } finally {
      setToggling(false);
    }
  }

  const tabs: { id: TabId; label: string; icon: typeof Radio }[] = [
    { id: 'volume', label: 'Volume Booster', icon: Volume2 },
    { id: 'live', label: 'Device Enhancer', icon: Radio },
    { id: 'eq', label: 'SONIQ EQ & Spatial', icon: Sliders },
    { id: 'media', label: 'Media & Video Boost', icon: Film },
    { id: 'benchmarks', label: 'Benchmark Lab', icon: BarChart3 },
  ];

  return (
    <div className="min-h-screen bg-[#090B0E] text-[#E6EDF3]">
      <header className="sticky top-0 z-20 border-b border-[#222B38] bg-[#090B0E]/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-cyan-500/40 bg-cyan-500/10 text-cyan-400">
              <Activity className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight sm:text-lg">
                SONIQ AI Speech &amp; Audio Engine
              </h1>
              <p className="font-mono-tech text-[11px] text-slate-400">
                100% Local Open-Source Stack · 48 kHz · BS.1770-4 (-16 LUFS)
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              disabled={toggling || backendOk === false}
              onClick={() => void toggleMasterBoost()}
              className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                liveStatus?.running
                  ? 'border border-emerald-400/60 bg-emerald-500/20 text-emerald-200 hover:bg-emerald-500/30'
                  : 'bg-cyan-500 text-slate-950 hover:bg-cyan-400'
              } disabled:opacity-50`}
            >
              <Power className="h-3.5 w-3.5" />
              {liveStatus?.running
                ? `BOOST ON (+${config.volume_boost_db.toFixed(0)} dB)`
                : 'TURN BOOST ON'}
            </button>

            <span
              className={`font-mono-tech inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] ${
                backendOk
                  ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                  : backendOk === false
                  ? 'border-rose-500/40 bg-rose-500/10 text-rose-300'
                  : 'border-slate-700 bg-slate-800/40 text-slate-400'
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  backendOk ? 'bg-emerald-400' : backendOk === false ? 'bg-rose-400' : 'bg-slate-400'
                }`}
              />
              {backendOk ? 'DSP Engine Online' : backendOk === false ? 'Backend Offline' : 'Connecting...'}
            </span>
          </div>
        </div>

        <nav className="mx-auto flex max-w-7xl gap-1 overflow-x-auto px-4 pb-2.5 sm:px-6">
          {tabs.map((t) => {
            const Icon = t.icon;
            const active = tab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={`inline-flex shrink-0 items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-medium transition ${
                  active
                    ? 'border border-cyan-500/40 bg-cyan-500/10 text-cyan-200'
                    : 'border border-transparent text-slate-400 hover:bg-[#10141A] hover:text-slate-200'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {t.label}
              </button>
            );
          })}
        </nav>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        {headerError && (
          <div className="mb-4 flex items-center justify-between gap-3 rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
            <span className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" />
              {headerError}
            </span>
            <button
              type="button"
              aria-label="Dismiss error"
              onClick={() => setHeaderError(null)}
              className="rounded p-1 text-rose-300 hover:bg-rose-500/20"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
        {tab === 'volume' && (
          <VolumeBoosterPanel
            config={config}
            onChangeConfig={setConfig}
            externalLiveStatus={liveStatus}
            onChangeLiveStatus={setLiveStatus}
          />
        )}
        {tab === 'live' && <DeviceLivePanel config={config} onChangeConfig={setConfig} />}
        {tab === 'eq' && <SoniqEqPanel config={config} onChangeConfig={setConfig} />}
        {tab === 'media' && <MediaPipelinePanel config={config} />}
        {tab === 'benchmarks' && <BenchmarkLabPanel />}
      </main>
    </div>
  );
}

export default App;
