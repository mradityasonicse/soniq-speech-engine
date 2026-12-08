import { CheckCircle2, Download, FileAudio, Film, ShieldCheck, Sparkles, Upload } from 'lucide-react';
import { useState } from 'react';
import { api } from '../api';
import type { AcousticAuditResult, EnhanceJobResult, EnhancementConfig } from '../types';

interface Props {
  config: EnhancementConfig;
}

export function MediaPipelinePanel({ config }: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [audit, setAudit] = useState<AcousticAuditResult | null>(null);
  const [result, setResult] = useState<EnhanceJobResult | null>(null);
  const [busy, setBusy] = useState<'audit' | 'enhance' | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function runAudit() {
    if (!file) return;
    setError(null);
    setBusy('audit');
    try {
      const res = await api.auditMedia(file);
      setAudit(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function runEnhance() {
    if (!file) return;
    setError(null);
    setBusy('enhance');
    try {
      const res = await api.enhanceMedia(file, config);
      setAudit(res.audit);
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-5">
      <div className="rounded-xl border border-[#222B38] bg-[#10141A] p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-semibold">
              <Film className="h-4 w-4 text-cyan-400" />
              Post-Production Audio &amp; Bit-Exact Video Pipeline
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Diagnostic Acoustic Audit → Auto Paradigm Routing → ITU-R BS.1770-4 (-16.0 LUFS) → Cryptographic SHA-256 Video Stream-Copy Verification.
            </p>
          </div>
        </div>

        <div className="mt-4 flex flex-col gap-4 rounded-xl border border-dashed border-[#2C3748] bg-[#090B0E] p-5 sm:flex-row sm:items-center sm:justify-between">
          <label className="flex cursor-pointer items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-[#222B38] bg-[#10141A] text-cyan-400">
              <Upload className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-medium text-slate-200">
                {file ? file.name : 'Select WAV, FLAC, MP3, MP4, MOV, or MKV'}
              </div>
              <div className="text-xs text-slate-400">
                {file
                  ? `${(file.size / (1024 * 1024)).toFixed(2)} MB ready for local processing`
                  : '100% local execution — zero cloud uploads or API fees'}
              </div>
            </div>
            <input
              type="file"
              accept="audio/*,video/*"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0] ?? null;
                setFile(f);
                setAudit(null);
                setResult(null);
                setError(null);
              }}
            />
          </label>

          <div className="flex flex-wrap gap-2.5">
            <button
              type="button"
              disabled={!file || busy !== null}
              onClick={() => void runAudit()}
              className="inline-flex items-center gap-2 rounded-lg border border-[#222B38] bg-[#10141A] px-3.5 py-2 text-xs font-medium text-slate-200 hover:border-slate-600 disabled:opacity-40"
            >
              <FileAudio className="h-4 w-4 text-cyan-400" />
              {busy === 'audit' ? 'Auditing...' : '1. Acoustic Audit'}
            </button>
            <button
              type="button"
              disabled={!file || busy !== null}
              onClick={() => void runEnhance()}
              className="inline-flex items-center gap-2 rounded-lg bg-cyan-500 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-40"
            >
              <Sparkles className="h-4 w-4" />
              {busy === 'enhance' ? 'Processing...' : '2. Enhance & Normalize'}
            </button>
          </div>
        </div>

        {error && (
          <div className="mt-3 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
            {error}
          </div>
        )}
      </div>

      {audit && (
        <div className="rounded-xl border border-[#222B38] bg-[#10141A] p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">Step 1 — Diagnostic Acoustic Audit</h3>
            <span className="font-mono-tech rounded border border-cyan-500/40 bg-cyan-500/10 px-2.5 py-0.5 text-xs text-cyan-200">
              {audit.defect_class} → {audit.recommended_mode} (α={audit.recommended_alpha.toFixed(2)})
            </span>
          </div>
          <p className="mt-2 text-xs text-slate-300">{audit.rationale}</p>

          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
            <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <div className="text-[11px] text-slate-400">SNR Est.</div>
              <div className="font-mono-tech mt-1 text-sm font-semibold">{audit.snr_db} dB</div>
            </div>
            <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <div className="text-[11px] text-slate-400">RT60 Decay</div>
              <div className="font-mono-tech mt-1 text-sm font-semibold">{audit.rt60_est_s} s</div>
            </div>
            <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <div className="text-[11px] text-slate-400">-50 dB Cutoff</div>
              <div className="font-mono-tech mt-1 text-sm font-semibold">
                {audit.bandwidth_cutoff_khz} kHz
              </div>
            </div>
            <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <div className="text-[11px] text-slate-400">Raw Loudness</div>
              <div className="font-mono-tech mt-1 text-sm font-semibold">
                {audit.integrated_lufs} LUFS
              </div>
            </div>
            <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <div className="text-[11px] text-slate-400">Stream Info</div>
              <div className="font-mono-tech mt-1 text-sm font-semibold">
                {audit.sample_rate} Hz {audit.has_video ? `· ${audit.video_codec}` : ''}
              </div>
            </div>
          </div>
        </div>
      )}

      {result && (
        <div className="space-y-4 rounded-xl border border-emerald-500/30 bg-[#10141A] p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-emerald-300">
              <CheckCircle2 className="h-4 w-4" />
              Enhancement Complete — {result.speed_x_rt}x Real-Time (RTF {result.rtf})
            </div>
            <a
              href={result.download_url}
              download={result.output_filename}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
            >
              <Download className="h-3.5 w-3.5" />
              Download {result.output_filename}
            </a>
          </div>

          <div className="grid gap-3 sm:grid-cols-4">
            <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <div className="text-[11px] text-slate-400">Applied Paradigm</div>
              <div className="font-mono-tech mt-1 text-xs font-semibold text-cyan-300">
                {result.applied_mode} (α={result.applied_alpha.toFixed(2)})
              </div>
            </div>
            <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <div className="text-[11px] text-slate-400">ITU-R BS.1770-4</div>
              <div className="font-mono-tech mt-1 text-xs font-semibold">
                {result.before_lufs} → <span className="text-emerald-300">{result.after_lufs} LUFS</span>
              </div>
            </div>
            <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <div className="text-[11px] text-slate-400">True Peak Ceiling</div>
              <div className="font-mono-tech mt-1 text-xs font-semibold">
                {result.after_true_peak_dbtp} dBTP
              </div>
            </div>
            <div className="rounded-lg border border-[#222B38] bg-[#090B0E] p-3">
              <div className="text-[11px] text-slate-400">Bandwidth (-50 dB)</div>
              <div className="font-mono-tech mt-1 text-xs font-semibold">
                {result.before_bandwidth_khz} → {result.after_bandwidth_khz} kHz
              </div>
            </div>
          </div>

          {result.video_stream_copied && (
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-3.5 text-xs">
              <div className="flex items-center gap-2 font-semibold text-emerald-300">
                <ShieldCheck className="h-4 w-4" />
                Bit-Exact Video Stream-Copy:{' '}
                {result.video_bit_exact_verified ? 'VERIFIED (0 Generation Loss)' : 'Mismatch'}
              </div>
              <div className="font-mono-tech mt-1.5 space-y-0.5 break-all text-[11px] text-slate-400">
                <div>Before SHA-256: {result.video_sha256_before}</div>
                <div>After SHA-256:  {result.video_sha256_after}</div>
              </div>
            </div>
          )}

          {result.video_stream_copied ? (
            <video controls src={result.download_url} className="max-h-72 w-full rounded-lg bg-black" />
          ) : (
            <audio controls src={result.download_url} className="w-full" />
          )}
        </div>
      )}
    </div>
  );
}
