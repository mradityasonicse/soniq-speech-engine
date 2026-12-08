"""FastAPI REST API & Control Plane for SONIQ AI Speech Enhancement."""

from __future__ import annotations

from contextlib import asynccontextmanager
import json
import shutil
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from app.benchmarks.suite import run_benchmark_suite
from app.dsp.biquad_eq import compute_eq_frequency_response, get_eq_preset_bands
from app.dsp.live_device import LiveDeviceEngine, list_host_audio_devices
from app.dsp.media_pipeline import audit_media_file, process_media_file
from app.dsp.windows_volume import (
    find_vbcable_and_speaker_indices,
    get_windows_volume_state,
    launch_vbcable_installer,
    restore_default_output_speaker,
    set_master_volume,
    set_session_volume,
    switch_default_output_to_vbcable,
    sync_equalizer_apo_config,
)
from app.models import (
    AcousticAuditResult,
    AudioDeviceInfo,
    BenchmarkRunResponse,
    EQBandConfig,
    EQPresetName,
    EnhanceJobResult,
    EnhancementConfig,
    LiveEngineStartRequest,
    LiveEngineStatus,
    MasterVolumeUpdate,
    SessionVolumeUpdate,
    WindowsVolumeState,
)

BASE_DIR = Path(__file__).resolve().parent.parent
WORK_DIR = BASE_DIR / "workspace"
UPLOAD_DIR = WORK_DIR / "uploads"
OUTPUT_DIR = WORK_DIR / "outputs"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

live_engine = LiveDeviceEngine()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    yield
    if live_engine.status().running:
        live_engine.stop()
        restore_default_output_speaker()


app = FastAPI(
    title="SONIQ AI Speech Enhancement Engine",
    version="1.0.0",
    description="Local open-source AI speech enhancement, device WASAPI ring-buffer DSP, bit-exact video stream-copy, and ITU-R BS.1770-4 loudness normalization.",
    lifespan=_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok", "engine": "soniq-local-open-source"}


@app.get("/api/v1/devices", response_model=list[AudioDeviceInfo])
def get_devices() -> list[AudioDeviceInfo]:
    return list_host_audio_devices()


@app.get("/api/v1/windows/volume", response_model=WindowsVolumeState)
def windows_volume_status() -> WindowsVolumeState:
    return get_windows_volume_state(refresh_devices=not live_engine.status().running)


@app.post("/api/v1/windows/volume/master", response_model=WindowsVolumeState)
def windows_volume_master(body: MasterVolumeUpdate) -> WindowsVolumeState:
    return set_master_volume(volume_pct=body.volume_pct, muted=body.muted)


@app.post("/api/v1/windows/volume/session", response_model=WindowsVolumeState)
def windows_volume_session(body: SessionVolumeUpdate) -> WindowsVolumeState:
    return set_session_volume(pid=body.pid, volume_pct=body.volume_pct, muted=body.muted)


@app.post("/api/v1/windows/apo/sync")
def windows_apo_sync(config: EnhancementConfig) -> dict[str, object]:
    bands = config.eq_bands if config.eq_bands else get_eq_preset_bands(config.eq_preset)
    ok, msg = sync_equalizer_apo_config(config, bands)
    return {"synced": ok, "detail": msg}


@app.post("/api/v1/windows/vbcable/setup")
def windows_vbcable_setup() -> dict[str, str]:
    try:
        status, installer_path = launch_vbcable_installer(WORK_DIR / "installers")
        return {"status": status, "installer": installer_path}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to launch VB-Cable installer: {exc}") from exc


@app.post("/api/v1/live/system-boost/start", response_model=LiveEngineStatus)
def start_system_wide_boost(config: EnhancementConfig) -> LiveEngineStatus:
    installed, cap_idx, spk_idx = find_vbcable_and_speaker_indices(refresh=not live_engine.status().running)
    if not installed or cap_idx is None or spk_idx is None:
        raise HTTPException(
            status_code=400,
            detail="VB-Audio Virtual Cable not detected yet. Run install_driver.bat once and refresh.",
        )
    switch_default_output_to_vbcable()
    req = LiveEngineStartRequest(
        input_device_index=cap_idx,
        output_device_index=spk_idx,
        sample_rate=config.sample_rate,
        block_size=1024,
        ring_buffer_blocks=16,
        config=config,
    )
    try:
        return live_engine.start(req)
    except Exception as exc:
        restore_default_output_speaker()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/live/status", response_model=LiveEngineStatus)
def get_live_status() -> LiveEngineStatus:
    return live_engine.status()


@app.post("/api/v1/live/start", response_model=LiveEngineStatus)
def start_live_engine(req: LiveEngineStartRequest) -> LiveEngineStatus:
    try:
        return live_engine.start(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/live/stop", response_model=LiveEngineStatus)
def stop_live_engine() -> LiveEngineStatus:
    st = live_engine.stop()
    restore_default_output_speaker()
    return st


@app.post("/api/v1/live/config", response_model=LiveEngineStatus)
def update_live_config(config: EnhancementConfig) -> LiveEngineStatus:
    return live_engine.update_config(config)


@app.get("/api/v1/eq/presets/{preset}", response_model=list[EQBandConfig])
def get_preset_bands(preset: EQPresetName) -> list[EQBandConfig]:
    return get_eq_preset_bands(preset)


@app.post("/api/v1/eq/response")
def get_eq_response(bands: list[EQBandConfig], sample_rate: int = 48000) -> list[dict[str, float]]:
    return compute_eq_frequency_response(bands, sample_rate=sample_rate)


def _save_upload(upload: UploadFile) -> Path:
    suffix = Path(upload.filename or "audio.wav").suffix or ".wav"
    dst = UPLOAD_DIR / f"{uuid.uuid4().hex[:10]}{suffix}"
    with dst.open("wb") as f:
        shutil.copyfileobj(upload.file, f)
    if dst.stat().st_size == 0:
        dst.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    return dst


def _prune_old_outputs(max_keep: int = 20) -> None:
    files = sorted(
        (p for p in OUTPUT_DIR.iterdir() if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in files[max_keep:]:
        old.unlink(missing_ok=True)


@app.post("/api/v1/audit", response_model=AcousticAuditResult)
def audit_uploaded_media(file: UploadFile = File(...)) -> AcousticAuditResult:
    tmp_path = _save_upload(file)
    try:
        return audit_media_file(tmp_path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Audit failed: {exc}") from exc
    finally:
        tmp_path.unlink(missing_ok=True)


@app.post("/api/v1/enhance", response_model=EnhanceJobResult)
def enhance_uploaded_media(
    file: UploadFile = File(...),
    config_json: str = Form(default="{}"),
) -> EnhanceJobResult:
    tmp_path = _save_upload(file)
    try:
        raw_cfg = json.loads(config_json) if config_json.strip() else {}
        config = EnhancementConfig(**raw_cfg)
        res = process_media_file(tmp_path, OUTPUT_DIR, config)
        _prune_old_outputs()
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Enhancement failed: {exc}") from exc
    finally:
        tmp_path.unlink(missing_ok=True)


@app.get("/api/v1/outputs/{filename}")
def download_output(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    target = OUTPUT_DIR / safe_name
    if not target.exists():
        raise HTTPException(status_code=404, detail="Processed file not found")
    return FileResponse(path=target, filename=safe_name)


@app.post("/api/v1/benchmarks/run", response_model=BenchmarkRunResponse)
def execute_benchmarks() -> BenchmarkRunResponse:
    return run_benchmark_suite()


FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"
ICO_PATH = BASE_DIR.parent / "soniq.ico"


@app.get("/favicon.ico", include_in_schema=False)
def serve_favicon_ico() -> Response:
    if ICO_PATH.exists():
        return FileResponse(ICO_PATH, media_type="image/x-icon")
    return Response(status_code=204)


@app.get("/favicon.svg", include_in_schema=False)
def serve_favicon_svg() -> Response:
    svg = FRONTEND_DIST / "favicon.svg"
    if svg.exists():
        return FileResponse(svg, media_type="image/svg+xml")
    return Response(status_code=204)


if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/")
    def serve_frontend() -> FileResponse:
        return FileResponse(FRONTEND_DIST / "index.html")
