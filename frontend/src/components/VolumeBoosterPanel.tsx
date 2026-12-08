import {
  AlertTriangle,
  Download,
  Flame,
  Play,
  RefreshCw,
  ShieldCheck,
  Square,
  Volume2,
  VolumeX,
  Zap,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import type { EnhancementConfig, LiveEngineStatus, WindowsVolumeState } from '../types';

interface Props {
  config: EnhancementConfig;
  onChangeConfig: (next: EnhancementConfig) => void;
  externalLiveStatus?: LiveEngineStatus | null;
  onChangeLiveStatus?: (next: LiveEngineStatus) => void;
}

const BOOST_PRESETS = [
  { label: 'Original', db: 0, max: 0, bass: 0, clarity: 0 },
  { label: 'Smooth +6 dB', db: 6.0, max: 0.4, bass: 1.5, clarity: 1.5 },
  { label: 'Clear +9 dB', db: 9.0, max: 0.55, bass: 2.5, clarity: 2.0 },
  { label: 'Rich +14 dB', db: 14.0, max: 0.75, bass: 4.0, clarity: 3.0 },
  { label: 'Power +18 dB', db: 18.0, max: 0.85, bass: 5.5, clarity: 4.0 },
  { label: 'Max Smooth +24 dB', db: 24.0, max: 1.0, bass: 7.0, clarity: 5.0 },
];

export function VolumeBoosterPanel({
  config,
  onChangeConfig,
  externalLiveStatus,
  onChangeLiveStatus,
}: Props) {
  const [winState, setWinState] = useState<WindowsVolumeState | null>(null);
  const [internalLive, setInternalLive] = useState<LiveEngineStatus | null>(null);
  const liveStatus = externalLiveStatus !== undefined ? externalLiveStatus : internalLive;
  const setLiveStatus = (next: LiveEngineStatus) => {
    setInternalLive(next);
    onChangeLiveStatus?.(next);
  };
  const [driverMsg, setDriverMsg] = useState<string | null>(null);
  const [busyDriver, setBusyDriver] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Instant Web Audio local file preview booster
  const [previewFile, setPreviewFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [playingPreview, setPlayingPreview] = useState(false);
  const audioElRef = useRef<HTMLAudioElement | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const gainNodeRef = useRef<GainNode | null>(null);
  const bassNodeRef = useRef<BiquadFilterNode | null>(null);
  const clarityNodeRef = useRef<BiquadFilterNode | null>(null);

  async function refreshAll() {
    setError(null);
    try {
      const [st, live] = await Promise.all([api.getWindowsVolume(), api.liveStatus()]);
      setWinState(st);
      setLiveStatus(live);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  useEffect(() => {
    void refreshAll();
  }, []);

  useEffect(() => {
    if (!liveStatus?.running) return;
    const id = window.setInterval(() => {
      void api.liveStatus().then(setLiveStatus).catch(() => {});
    }, 600);
    return () => window.clearInterval(id);
  }, [liveStatus?.running]);

  // Live update running system boost engine when slider/EQ/maximizer changes
  useEffect(() => {
    if (!liveStatus?.running) return;
    const t = window.setTimeout(() => {
      void api
        .updateLiveConfig({ ...config, mode: 'bypass' })
        .then(setLiveStatus)
        .catch(() => {});
    }, 60);
    return () => window.clearTimeout(t);
  }, [config, liveStatus?.running]);

  // Live update Web Audio Gain + Bass + Clarity for instant preview player
  useEffect(() => {
    if (!audioCtxRef.current || !gainNodeRef.current) return;
    const now = audioCtxRef.current.currentTime;
    const effectiveDb = config.volume_boost_db + config.maximizer_intensity * 6.0;
    const scalar = Math.pow(10, effectiveDb / 20);
    gainNodeRef.current.gain.setTargetAtTime(scalar, now, 0.02);
    if (bassNodeRef.current) {
      bassNodeRef.current.gain.setTargetAtTime(config.bass_punch_db, now, 0.02);
    }
    if (clarityNodeRef.current) {
      clarityNodeRef.current.gain.setTargetAtTime(config.clarity_boost_db, now, 0.02);
    }
  }, [
    config.volume_boost_db,
    config.maximizer_intensity,
    config.bass_punch_db,
    config.clarity_boost_db,
  ]);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      if (audioCtxRef.current) void audioCtxRef.current.close();
    };
  }, [previewUrl]);

  async function updateMaster(volume_pct?: number, muted?: boolean) {
    try {
      const next = await api.setMasterVolume({ volume_pct, muted });
      setWinState(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function updateSession(pid: number, volume_pct?: number, muted?: boolean) {
    try {
      const next = await api.setSessionVolume({ pid, volume_pct, muted });
      setWinState(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function launchVbCableSetup() {
    setBusyDriver(true);
    setDriverMsg(null);
    setError(null);
    try {
      const res = await api.setupVbCable();
      if (res.status === 'launched') {
        setDriverMsg(
          `Signed VB-Cable installer launched (${res.installer}). Click "Install Driver" in the popup, then click Refresh.`
        );
      } else {
        setError(
          'Windows blocked UAC elevation from this background server session. Double-click SONIQ Install Driver on your Desktop (or install_driver.bat), click Yes -> Install Driver, then click Refresh.'
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyDriver(false);
    }
  }

  async function toggleWholeSystemBoost() {
    setBusyDriver(true);
    setError(null);
    try {
      if (liveStatus?.running) {
        const next = await api.stopLive();
        setLiveStatus(next);
      } else {
        const next = await api.startSystemBoost({ ...config, mode: 'bypass' });
        setLiveStatus(next);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyDriver(false);
    }
  }

  function handleSelectPreview(file: File | null) {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setPlayingPreview(false);
    setPreviewFile(file);
    setPreviewUrl(file ? URL.createObjectURL(file) : null);
    window.setTimeout(() => audioElRef.current?.load(), 0);
  }

  async function togglePreviewPlay() {
    const el = audioElRef.current;
    if (!el) return;

    if (!audioCtxRef.current) {
      const ctx = new AudioContext();
      const src = ctx.createMediaElementSource(el);

      const bass = ctx.createBiquadFilter();
      bass.type = 'lowshelf';
      bass.frequency.value = 110;
      bass.gain.value = config.bass_punch_db;

      const clarity = ctx.createBiquadFilter();
      clarity.type = 'peaking';
      clarity.frequency.value = 3400;
      clarity.Q.value = 1.1;
      clarity.gain.value = config.clarity_boost_db;

      const gain = ctx.createGain();
      gain.gain.value = Math.pow(
        10,
        (config.volume_boost_db + config.maximizer_intensity * 6.0) / 20
      );

      const limiter = ctx.createDynamicsCompressor();
      limiter.threshold.value = -2.0;
      limiter.knee.value = 5.0;
      limiter.ratio.value = 20.0;
      limiter.attack.value = 0.001;
      limiter.release.value = 0.10;

      src
        .connect(bass)
        .connect(clarity)
        .connect(gain)
        .connect(limiter)
        .connect(ctx.destination);

      audioCtxRef.current = ctx;
      gainNodeRef.current = gain;
      bassNodeRef.current = bass;
      clarityNodeRef.current = clarity;
    }

    if (audioCtxRef.current.state === 'suspended') {
      await audioCtxRef.current.resume();
    }

    if (el.paused) {
      await el.play();
      setPlayingPreview(true);
    } else {
      el.pause();
      setPlayingPreview(false);
    }
  }

  const pctEquivalent = Math.round(Math.pow(10, config.volume_boost_db / 20) * 100);

  return (
    <div className="space-y-5">
      {/* Main Preamp Boost + RMS Maximizer + Bass & Clarity */}
      <div className="rounded-xl border border-[#222B38] bg-[#10141A] p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-semibold">
              <Zap className="h-4 w-4 text-cyan-400" />
              SONIQ Ultra Volume Booster &amp; Loudness Maximizer
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Up to +30 dB drive + noise-gated RMS Loudness Maximizer + psychoacoustic laptop bass &amp; vocal clarity with zero-clipping brickwall limiter.
            </p>
          </div>
          <div className="text-right">
            <div className="font-mono-tech text-2xl font-bold text-cyan-300">
              +{config.volume_boost_db.toFixed(1)} dB
            </div>
            <div className="font-mono-tech text-[11px] text-slate-400">
              {pctEquivalent}% preamp · {Math.round(config.maximizer_intensity * 100)}% maximizer
            </div>
          </div>
        </div>

        <div className="mt-5 space-y-4">
          <input
            type="range"
            aria-label="Preamp volume boost in decibels"
            min={0}
            max={24}
            step={0.5}
            value={config.volume_boost_db}
            onChange={(e) =>
              onChangeConfig({ ...config, volume_boost_db: Number(e.target.value) })
            }
            className="w-full"
          />

          <div className="flex flex-wrap gap-2">
            {BOOST_PRESETS.map((p) => {
              const active =
                Math.abs(config.volume_boost_db - p.db) < 0.2 &&
                Math.abs(config.maximizer_intensity - p.max) < 0.05 &&
                Math.abs(config.bass_punch_db - p.bass) < 0.2 &&
                Math.abs(config.clarity_boost_db - p.clarity) < 0.2;
              const isUltra = p.db >= 24;
              return (
                <button
                  key={p.label}
                  type="button"
                  onClick={() =>
                    onChangeConfig({
                      ...config,
                      volume_boost_db: p.db,
                      maximizer_intensity: p.max,
                      bass_punch_db: p.bass,
                      clarity_boost_db: p.clarity,
                      multiband_comp_enabled: false,
                      eq_preset: 'flat',
                    })
                  }
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                    active
                      ? isUltra
                        ? 'border-amber-400/80 bg-amber-500/20 text-amber-200'
                        : 'border-cyan-500/60 bg-cyan-500/15 text-cyan-200'
                      : 'border-[#222B38] bg-[#090B0E] text-slate-300 hover:border-slate-700'
                  }`}
                >
                  {isUltra && <Flame className="h-3.5 w-3.5 text-amber-400" />}
                  {p.label}
                </button>
              );
            })}
          </div>

          {/* 3 Ultra Enhancement Sliders */}
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3 text-xs">
              <div className="flex justify-between">
                <span className="text-slate-300">RMS Loudness Maximizer</span>
                <span className="font-mono-tech text-cyan-300">
                  {Math.round(config.maximizer_intensity * 100)}%
                </span>
              </div>
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={config.maximizer_intensity}
                onChange={(e) =>
                  onChangeConfig({ ...config, maximizer_intensity: Number(e.target.value) })
                }
                className="mt-2 w-full"
              />
              <div className="mt-1 text-[10px] text-slate-500">
                Lifts quiet dialogue &amp; soft music without boosting silence hiss
              </div>
            </div>

            <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3 text-xs">
              <div className="flex justify-between">
                <span className="text-slate-300">Laptop Bass Punch</span>
                <span className="font-mono-tech text-emerald-300">
                  +{config.bass_punch_db.toFixed(1)} dB
                </span>
              </div>
              <input
                type="range"
                min={0}
                max={9}
                step={0.5}
                value={config.bass_punch_db}
                onChange={(e) =>
                  onChangeConfig({ ...config, bass_punch_db: Number(e.target.value) })
                }
                className="mt-2 w-full"
              />
              <div className="mt-1 text-[10px] text-slate-500">
                Smooth 100 Hz warmth shelf with 35 Hz speaker protection
              </div>
            </div>

            <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3 text-xs">
              <div className="flex justify-between">
                <span className="text-slate-300">Vocal &amp; Air Clarity</span>
                <span className="font-mono-tech text-cyan-300">
                  +{config.clarity_boost_db.toFixed(1)} dB
                </span>
              </div>
              <input
                type="range"
                min={0}
                max={8}
                step={0.5}
                value={config.clarity_boost_db}
                onChange={(e) =>
                  onChangeConfig({ ...config, clarity_boost_db: Number(e.target.value) })
                }
                className="mt-2 w-full"
              />
              <div className="mt-1 text-[10px] text-slate-500">
                2.4–7.5 kHz vocal presence &amp; crispness boost
              </div>
            </div>
          </div>

          {/* Whole-System VB-Cable Routing Status */}
          {winState && !winState.vbcable_installed ? (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs">
              <div className="flex items-start gap-2.5 text-amber-100">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                <div>
                  <div className="font-semibold text-amber-200">
                    1-Time Signed Virtual Cable Setup Needed for Whole-System Boost
                  </div>
                  <p className="mt-0.5 text-amber-100/80">
                    Click the button (or double-click <span className="font-mono-tech">SONIQ Install Driver</span> on your Desktop) once to install signed VB-Cable. Then clicking <b>Start Whole-System Boost</b> auto-routes all Windows apps through SONIQ!
                  </p>
                </div>
              </div>
              <button
                type="button"
                disabled={busyDriver}
                onClick={() => void launchVbCableSetup()}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-amber-400 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-amber-300 disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" />
                {busyDriver ? 'Opening...' : 'Install Signed VB-Cable'}
              </button>
            </div>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-emerald-500/35 bg-emerald-500/10 p-3.5 text-xs">
              <div className="space-y-0.5">
                <div className="flex items-center gap-2 font-semibold text-emerald-300">
                  <ShieldCheck className="h-4 w-4" />
                  {liveStatus?.running
                    ? `Whole-System Boost LIVE (${liveStatus.input_device} → ${liveStatus.output_device})`
                    : 'Signed VB-Cable Ready — Click Once to Auto-Route & Boost Entire Laptop'}
                </div>
                {liveStatus?.running && (
                  <div className="font-mono-tech text-[11px] text-emerald-100/80">
                    In: {liveStatus.input_dbfs.toFixed(1)} dBFS → Out: {liveStatus.output_dbfs.toFixed(1)} dBFS · Latency {liveStatus.latency_ms.toFixed(1)} ms
                  </div>
                )}
              </div>

              <button
                type="button"
                disabled={busyDriver}
                onClick={() => void toggleWholeSystemBoost()}
                className={`inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold transition ${
                  liveStatus?.running
                    ? 'border border-rose-500/40 bg-rose-500/20 text-rose-200 hover:bg-rose-500/30'
                    : 'bg-emerald-500 text-slate-950 hover:bg-emerald-400'
                } disabled:opacity-50`}
              >
                {liveStatus?.running ? <Square className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                {liveStatus?.running ? 'Stop System Boost' : 'Start Whole-System Boost'}
              </button>
            </div>
          )}

          {driverMsg && (
            <div className="font-mono-tech rounded border border-cyan-500/30 bg-cyan-500/10 p-2.5 text-[11px] text-cyan-200">
              {driverMsg}
            </div>
          )}
        </div>
      </div>

      {/* Instant Live Audio/Video Boost Player (Works immediately with zero driver!) */}
      <div className="rounded-xl border border-[#222B38] bg-[#10141A] p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold">
              Instant Live Ultra Boost Player (Works Immediately on Local Files)
            </h3>
            <p className="mt-0.5 text-xs text-slate-400">
              Pick any quiet MP3, WAV, or MP4 file and hear live +{config.volume_boost_db.toFixed(1)} dB + Bass Punch + Clarity + Limiter immediately.
            </p>
          </div>
          <label className="cursor-pointer rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3.5 py-2 text-xs font-medium text-cyan-200 hover:bg-cyan-500/20">
            {previewFile ? previewFile.name : 'Choose Audio / Video File'}
            <input
              type="file"
              accept="audio/*,video/*"
              className="hidden"
              onChange={(e) => handleSelectPreview(e.target.files?.[0] ?? null)}
            />
          </label>
        </div>

        {previewUrl && (
          <div className="mt-3 flex flex-wrap items-center gap-3 rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
            <button
              type="button"
              onClick={() => void togglePreviewPlay()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400"
            >
              {playingPreview ? <Square className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
              {playingPreview ? 'Pause Boosted Audio' : `Play at +${config.volume_boost_db.toFixed(1)} dB`}
            </button>
            <audio
              ref={audioElRef}
              src={previewUrl}
              controls
              onPlay={() => setPlayingPreview(true)}
              onPause={() => setPlayingPreview(false)}
              className="h-8 flex-1"
            />
          </div>
        )}
      </div>

      {/* Windows Master Speaker & Per-App Mixer */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-4 rounded-xl border border-[#222B38] bg-[#10141A] p-5">
          <div className="flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-sm font-semibold">
              <Volume2 className="h-4 w-4 text-emerald-400" />
              Windows Master Output Volume (0–100%)
            </h3>
            <button
              type="button"
              onClick={() => void refreshAll()}
              className="inline-flex items-center gap-1 rounded border border-[#222B38] bg-[#090B0E] px-2 py-1 text-[11px] text-slate-300 hover:border-slate-600"
            >
              <RefreshCw className="h-3 w-3" /> Refresh
            </button>
          </div>

          {error && (
            <div className="rounded border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-200">
              {error}
            </div>
          )}

          {winState && (
            <div className="space-y-3 rounded-lg border border-[#222B38] bg-[#090B0E] p-4">
              <div className="flex items-center justify-between text-xs">
                <span className="truncate font-medium text-slate-200">
                  {winState.master_device_name}
                </span>
                <span className="font-mono-tech text-emerald-300">
                  {winState.master_muted ? 'MUTED' : `${winState.master_volume_pct}%`}
                </span>
              </div>

              <div className="flex items-center gap-3">
                <button
                  type="button"
                  aria-label={winState.master_muted ? 'Unmute master output' : 'Mute master output'}
                  onClick={() => void updateMaster(undefined, !winState.master_muted)}
                  className="rounded-lg border border-[#222B38] bg-[#10141A] p-2 text-slate-200 hover:border-slate-600"
                >
                  {winState.master_muted ? (
                    <VolumeX className="h-4 w-4 text-rose-400" />
                  ) : (
                    <Volume2 className="h-4 w-4 text-emerald-400" />
                  )}
                </button>
                <input
                  type="range"
                  aria-label="Windows master output volume percentage"
                  min={0}
                  max={100}
                  value={winState.master_volume_pct}
                  onChange={(e) => void updateMaster(Number(e.target.value), false)}
                  className="w-full"
                />
              </div>
            </div>
          )}
        </div>

        <div className="rounded-xl border border-[#222B38] bg-[#10141A] p-5">
          <h3 className="text-sm font-semibold">Active Windows App Mixer</h3>
          <p className="mt-0.5 text-xs text-slate-400">
            Adjust individual application volumes on your Windows audio mixer.
          </p>

          <div className="mt-3 max-h-64 space-y-2.5 overflow-y-auto pr-1">
            {winState?.sessions.map((sess) => (
              <div
                key={sess.pid}
                className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3 text-xs"
              >
                <div className="flex items-center justify-between">
                  <span className="font-medium text-slate-200">{sess.name}</span>
                  <span className="font-mono-tech text-slate-400">
                    {sess.muted ? 'MUTED' : `${sess.volume_pct}%`}
                  </span>
                </div>
                <div className="mt-2 flex items-center gap-2.5">
                  <button
                    type="button"
                    onClick={() => void updateSession(sess.pid, undefined, !sess.muted)}
                    className="rounded border border-[#222B38] bg-[#10141A] px-2 py-1 text-[11px] text-slate-300"
                  >
                    {sess.muted ? 'Unmute' : 'Mute'}
                  </button>
                  <input
                    type="range"
                    min={0}
                    max={100}
                    value={sess.volume_pct}
                    onChange={(e) =>
                      void updateSession(sess.pid, Number(e.target.value), false)
                    }
                    className="w-full"
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
