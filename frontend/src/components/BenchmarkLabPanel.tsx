import { BarChart3, CheckCircle2, Cpu, Play, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import { api } from '../api';
import type { BenchmarkRunResponse } from '../types';

export function BenchmarkLabPanel() {
  const [data, setData] = useState<BenchmarkRunResponse | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function runSuite() {
    setRunning(true);
    setError(null);
    try {
      const res = await api.runBenchmarks();
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[#222B38] bg-[#10141A] p-5">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold">
            <BarChart3 className="h-4 w-4 text-cyan-400" />
            Empirical Defect-Split Benchmark &amp; Architecture Blueprint
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Executes live 48 kHz Defect-Split evaluation (ESTOI, SNR Delta, RTF, Bandwidth, LUFS) + H.264 MP4 SHA-256 stream-copy check.
          </p>
        </div>

        <button
          type="button"
          disabled={running}
          onClick={() => void runSuite()}
          className="inline-flex items-center gap-2 rounded-lg bg-cyan-500 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
        >
          <Play className="h-4 w-4" />
          {running ? 'Running Suite...' : 'Run Live Benchmark Suite'}
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
          {error}
        </div>
      )}

      {data && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-500/30 bg-[#10141A] p-4 text-xs">
            <div className="flex items-center gap-2 font-semibold text-emerald-300">
              <ShieldCheck className="h-4 w-4" />
              H.264 MP4 Stream-Copy Bit-Exact Verification:{' '}
              {data.video_bit_exact_passed ? 'PASSED' : 'FAILED'}
            </div>
            <div className="font-mono-tech text-[11px] text-slate-400">
              SHA-256: {data.video_sha256}
            </div>
          </div>

          <div className="overflow-x-auto rounded-xl border border-[#222B38] bg-[#10141A]">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#222B38] bg-[#090B0E] text-[11px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-3.5 py-2.5">Scenario</th>
                  <th className="px-3.5 py-2.5">Engine</th>
                  <th className="px-3.5 py-2.5">RTF</th>
                  <th className="px-3.5 py-2.5">Speed</th>
                  <th className="px-3.5 py-2.5">ESTOI</th>
                  <th className="px-3.5 py-2.5">SNR Δ</th>
                  <th className="px-3.5 py-2.5">BW (-50dB)</th>
                  <th className="px-3.5 py-2.5">LUFS / dBTP</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1B222D]">
                {data.entries.map((row, idx) => (
                  <tr key={idx} className="hover:bg-[#151B23]">
                    <td className="px-3.5 py-2 font-medium text-slate-200">{row.scenario}</td>
                    <td className="px-3.5 py-2 text-cyan-300">{row.engine_name}</td>
                    <td className="font-mono-tech px-3.5 py-2">{row.rtf.toFixed(4)}</td>
                    <td className="font-mono-tech px-3.5 py-2">{row.speed_x_rt}x</td>
                    <td className="font-mono-tech px-3.5 py-2 font-semibold text-emerald-300">
                      {row.estoi.toFixed(3)}
                    </td>
                    <td className="font-mono-tech px-3.5 py-2">
                      {row.snr_delta_db >= 0 ? `+${row.snr_delta_db}` : row.snr_delta_db} dB
                    </td>
                    <td className="font-mono-tech px-3.5 py-2">{row.bandwidth_khz} kHz</td>
                    <td className="font-mono-tech px-3.5 py-2 text-slate-300">
                      {row.integrated_lufs} / {row.true_peak_dbtp}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Architectural Decision Flowchart & Pitfall Guards */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-[#222B38] bg-[#10141A] p-5">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <Cpu className="h-4 w-4 text-cyan-400" />
            3-Step Architectural Decision Pipeline
          </h3>
          <ol className="mt-3 space-y-2.5 text-xs text-slate-300">
            <li className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <span className="font-semibold text-cyan-300">1. Diagnostic Acoustic Audit:</span>{' '}
              Measure SNR, RT60 decay, and -50 dB PSD bandwidth. Route close-mic noise to{' '}
              <span className="font-mono-tech">Neural Mask (80% blend)</span>; route RT60 &gt; 0.45s or &lt; 4.5 kHz muffled audio to{' '}
              <span className="font-mono-tech">Dereverb + BWE</span>.
            </li>
            <li className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <span className="font-semibold text-cyan-300">2. Latency &amp; Container Routing:</span>{' '}
              Interactive voice runs via local WASAPI ring-buffer DSP (&lt;50 ms); MP4/MOV media uses zero-loss{' '}
              <span className="font-mono-tech">ffmpeg -c:v copy</span> with SHA-256 verification.
            </li>
            <li className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <span className="font-semibold text-cyan-300">3. Master Output Calibration:</span>{' '}
              Enforce ITU-R BS.1770-4 <span className="font-mono-tech">-16.0 LUFS / -1.0 dBTP</span>, AutoEq Harman target curves, and spatial rendering.
            </li>
          </ol>
        </div>

        <div className="rounded-xl border border-[#222B38] bg-[#10141A] p-5">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <CheckCircle2 className="h-4 w-4 text-emerald-400" />
            Implemented Production Pitfall Safeguards
          </h3>
          <ul className="mt-3 space-y-2.5 text-xs text-slate-300">
            <li className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <span className="font-semibold text-emerald-300">Circular Ring Buffering:</span>{' '}
              Thread-safe fixed-capacity ring buffers absorb inference latency jitter and track underrun/overrun counters.
            </li>
            <li className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <span className="font-semibold text-emerald-300">Anti-Aliased Resampling:</span>{' '}
              Polyphase <span className="font-mono-tech">resample_poly</span> prevents 16/44.1/48 kHz sample-rate folding distortion.
            </li>
            <li className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <span className="font-semibold text-emerald-300">WER Paradox Guard (α = 0.80):</span>{' '}
              Blending 80% suppressed + 20% original signal protects consonant onsets and downstream ASR accuracy.
            </li>
          </ul>
        </div>
      </div>
    </div>
  );
}
