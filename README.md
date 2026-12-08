# SONIQ AI Speech & Whole-System Volume Booster

100% local, open-source Windows audio enhancement engine, whole-system `+30 dB` volume booster + RMS loudness maximizer, 24-band parametric EQ, bit-exact MP4/MOV video stream-copy pipeline, MCP server, and empirical Defect-Split benchmark suite.

## Core Capabilities

1. **Whole-System Windows Volume Booster & RMS Loudness Maximizer**
   - Routes Windows system playback (`CABLE Input -> CABLE Output -> Speaker WASAPI`) via `_IPolicyConfig` auto-endpoint switching with `WasapiSettings(auto_convert=True)` and circular ring buffers (`~23 ms` latency).
   - Up to **`+30.0 dB` preamp drive**, noise-gated **RMS Loudness Maximizer** (lifts quiet dialogue/music without amplifying silence hiss), **Psychoacoustic Laptop Bass Punch**, **Vocal & Air Clarity**, 3-band multiband dynamics, and a **4x oversampled brickwall limiter (`<= -1.0 dBTP`)**.
2. **Diagnostic Acoustic Audit & Speech Enhancement (`backend/app/dsp/enhancement.py`)**
   - Measures SNR, RT60 decay, active-speech `-50 dB` PSD bandwidth roll-off cutoff, and ITU-R BS.1770-4 integrated LUFS / true peak.
   - Routes close-mic additive noise to a **Non-Generative Neural Mask (`80%` $\alpha$-blend)** to prevent consonant gating / WER inflation, and routes reverberant or band-limited audio to **Spectral Dereverberation + Harmonic Bandwidth Extension (BWE)**.
3. **Bit-Exact Video Stream-Copy (`backend/app/dsp/media_pipeline.py`)**
   - Demuxes audio from `MP4 / MOV / MKV / WebM`, enhances & normalizes to `-16.0 LUFS`, remuxes via `ffmpeg -c:v copy` (zero video generation loss), and verifies identical elementary video stream **SHA-256** digests before and after.
4. **SONIQ EQ & Spatial Control Plane (`backend/app/dsp/biquad_eq.py`)**
   - Up to 24 RBJ parametric biquad bands, AutoEq curves (`Broadcast Voice`, `Harman 2018 Over-Ear`, `Harman 2018 In-Ear`, `Flat`), and spatial audio (`Stereo`, `Binaural Studio`, `Surround 7.1`, `Orbit`).
5. **FastAPI REST API, System Tray App & MCP Server**
   - Web Studio + REST API on `http://127.0.0.1:8765`, Windows System Tray (`backend/soniq_tray.py`), and stdio MCP server (`backend/app/mcp_server.py`).

## Quick Start (Windows)

```powershell
# 1. Backend setup (Python 3.12)
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# 2. Frontend build (Bun + Tailwind v3)
cd ..\frontend
bun install
bun run build

# 3. Optional 1-time signed VB-Cable setup for whole-system Windows routing
..\install_driver.bat

# 4. Launch server + tray + auto-enable whole-system boost
..\run.bat
```

## Verification

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```
