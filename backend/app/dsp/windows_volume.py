"""Windows Master Volume, Per-App Session Mixer, and Equalizer APO / FxSound integration."""

from __future__ import annotations

import ctypes
import os
import subprocess
import urllib.request
import zipfile
from pathlib import Path
from typing import Sequence

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT
from pycaw.pycaw import AudioUtilities

from app.dsp.live_device import list_host_audio_devices
from app.models import (
    EQBandConfig,
    EnhancementConfig,
    WindowsAppSession,
    WindowsVolumeState,
)

APO_CONFIG_PATH = Path(r"C:\Program Files\EqualizerAPO\config\config.txt")
FXSOUND_EXE_PATH = Path(r"C:\Program Files\FxSound LLC\FxSound\FxSound.exe")
_PREVIOUS_RENDER_ENDPOINT_ID: str | None = None


class _IPolicyConfig(comtypes.IUnknown):
    """Undocumented Windows CoreAudio COM interface for switching default audio endpoints."""

    _iid_ = GUID("{f8679f50-850a-41cf-9c72-430f290290c8}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetMixFormat", (["in"], ctypes.c_wchar_p, "pwstrDeviceId"), (["out"], ctypes.c_void_p, "ppFormat")),
        COMMETHOD([], HRESULT, "GetDeviceFormat", (["in"], ctypes.c_wchar_p, "pwstrDeviceId"), (["in"], ctypes.c_int, "bDefault"), (["out"], ctypes.c_void_p, "ppFormat")),
        COMMETHOD([], HRESULT, "ResetDeviceFormat", (["in"], ctypes.c_wchar_p, "pwstrDeviceId")),
        COMMETHOD([], HRESULT, "SetDeviceFormat", (["in"], ctypes.c_wchar_p, "pwstrDeviceId"), (["in"], ctypes.c_void_p, "pEndpointFormat"), (["in"], ctypes.c_void_p, "MixFormat")),
        COMMETHOD([], HRESULT, "GetProcessingPeriod", (["in"], ctypes.c_wchar_p, "pwstrDeviceId"), (["in"], ctypes.c_int, "bDefault"), (["out"], ctypes.c_void_p, "pmftDefaultPeriod"), (["out"], ctypes.c_void_p, "pmftMinimumPeriod")),
        COMMETHOD([], HRESULT, "SetProcessingPeriod", (["in"], ctypes.c_wchar_p, "pwstrDeviceId"), (["in"], ctypes.c_void_p, "pmftPeriod")),
        COMMETHOD([], HRESULT, "GetShareMode", (["in"], ctypes.c_wchar_p, "pwstrDeviceId"), (["out"], ctypes.c_void_p, "pMode")),
        COMMETHOD([], HRESULT, "SetShareMode", (["in"], ctypes.c_wchar_p, "pwstrDeviceId"), (["in"], ctypes.c_void_p, "mode")),
        COMMETHOD([], HRESULT, "GetPropertyValue", (["in"], ctypes.c_wchar_p, "pwstrDeviceId"), (["in"], ctypes.c_int, "bFxStore"), (["in"], ctypes.c_void_p, "key"), (["out"], ctypes.c_void_p, "pv")),
        COMMETHOD([], HRESULT, "SetPropertyValue", (["in"], ctypes.c_wchar_p, "pwstrDeviceId"), (["in"], ctypes.c_int, "bFxStore"), (["in"], ctypes.c_void_p, "key"), (["in"], ctypes.c_void_p, "pv")),
        COMMETHOD([], HRESULT, "SetDefaultEndpoint", (["in"], ctypes.c_wchar_p, "pwstrDeviceId"), (["in"], ctypes.c_int, "role")),
        COMMETHOD([], HRESULT, "SetEndpointVisibility", (["in"], ctypes.c_wchar_p, "pwstrDeviceId"), (["in"], ctypes.c_int, "bVisible")),
    ]


def switch_default_output_to_vbcable() -> bool:
    """Save current physical speaker endpoint and route Windows default output to CABLE Input."""
    global _PREVIOUS_RENDER_ENDPOINT_ID
    comtypes.CoInitialize()
    try:
        current = AudioUtilities.GetSpeakers()
        cur_name = str(getattr(current, "FriendlyName", "") or "")
        if "cable input" not in cur_name.lower():
            _PREVIOUS_RENDER_ENDPOINT_ID = str(current.id)

        target_id: str | None = None
        for dev in AudioUtilities.GetAllDevices():
            if (
                str(dev.id).startswith("{0.0.0.")
                and "Active" in str(dev.state)
                and "cable input" in str(dev.FriendlyName or "").lower()
            ):
                target_id = str(dev.id)
                break
        if not target_id:
            return False

        pc = comtypes.CoCreateInstance(
            GUID("{870af99c-171d-4f9e-af0d-e63df40c2bc9}"),
            _IPolicyConfig,
            comtypes.CLSCTX_ALL,
        )
        for role in (0, 1, 2):
            pc.SetDefaultEndpoint(target_id, role)
        return True
    finally:
        comtypes.CoUninitialize()


def restore_default_output_speaker() -> bool:
    """Restore the physical speaker endpoint saved before whole-system boost started."""
    global _PREVIOUS_RENDER_ENDPOINT_ID
    comtypes.CoInitialize()
    try:
        target_id = _PREVIOUS_RENDER_ENDPOINT_ID
        if not target_id:
            for dev in AudioUtilities.GetAllDevices():
                name = str(dev.FriendlyName or "").lower()
                if (
                    str(dev.id).startswith("{0.0.0.")
                    and "Active" in str(dev.state)
                    and "cable" not in name
                    and ("speaker" in name or "headphone" in name)
                ):
                    target_id = str(dev.id)
                    break
        if not target_id:
            return False

        pc = comtypes.CoCreateInstance(
            GUID("{870af99c-171d-4f9e-af0d-e63df40c2bc9}"),
            _IPolicyConfig,
            comtypes.CLSCTX_ALL,
        )
        for role in (0, 1, 2):
            pc.SetDefaultEndpoint(target_id, role)
        _PREVIOUS_RENDER_ENDPOINT_ID = None
        return True
    finally:
        comtypes.CoUninitialize()


def _apo_installed() -> bool:
    return APO_CONFIG_PATH.parent.exists()


def _fxsound_installed() -> bool:
    return FXSOUND_EXE_PATH.exists()


def find_vbcable_and_speaker_indices(refresh: bool = False) -> tuple[bool, int | None, int | None]:
    """Locate VB-Audio Virtual Cable capture endpoint and physical speaker output (preferring WASAPI)."""
    devices = list_host_audio_devices(refresh=refresh)
    # Prefer Windows WASAPI for lowest latency; fallback to DirectSound / MME
    priority = {"Windows WASAPI": 0, "Windows DirectSound": 1, "MME": 2}
    capture_candidates = [
        d for d in devices
        if d.max_input_channels > 0 and "cable output" in d.name.lower()
    ]
    capture_candidates.sort(key=lambda d: priority.get(d.hostapi, 9))
    cap_idx = capture_candidates[0].index if capture_candidates else None

    speaker_candidates = [
        d for d in devices
        if d.max_output_channels > 0
        and "cable" not in d.name.lower()
        and ("speaker" in d.name.lower() or "headphone" in d.name.lower() or d.is_default_output)
    ]
    speaker_candidates.sort(key=lambda d: (priority.get(d.hostapi, 9), 0 if d.is_default_output else 1))
    spk_idx = speaker_candidates[0].index if speaker_candidates else None
    return (cap_idx is not None), cap_idx, spk_idx


def get_windows_volume_state(refresh_devices: bool = False) -> WindowsVolumeState:
    """Query Windows default speaker endpoint volume, mute state, and active audio sessions."""
    comtypes.CoInitialize()
    try:
        speaker = AudioUtilities.GetSpeakers()
        ep = speaker.EndpointVolume
        master_pct = int(round(float(ep.GetMasterVolumeLevelScalar()) * 100.0))
        master_muted = bool(ep.GetMute())
        dev_name = str(getattr(speaker, "FriendlyName", None) or "Default Output Device")

        sessions: list[WindowsAppSession] = []
        seen_pids: set[int] = set()
        for sess in AudioUtilities.GetAllSessions():
            pid = int(getattr(sess, "ProcessId", 0) or 0)
            if pid in seen_pids:
                continue
            seen_pids.add(pid)
            proc_name = sess.Process.name() if sess.Process else "System Sounds"
            vol_iface = sess.SimpleAudioVolume
            pct = int(round(float(vol_iface.GetMasterVolume()) * 100.0))
            muted = bool(vol_iface.GetMute())
            sessions.append(
                WindowsAppSession(pid=pid, name=proc_name, volume_pct=pct, muted=muted)
            )

        vb_installed, vb_cap_idx, spk_out_idx = find_vbcable_and_speaker_indices(refresh=refresh_devices)

        return WindowsVolumeState(
            master_device_name=dev_name,
            master_volume_pct=max(0, min(100, master_pct)),
            master_muted=master_muted,
            equalizer_apo_installed=_apo_installed(),
            fxsound_installed=_fxsound_installed(),
            vbcable_installed=vb_installed,
            vbcable_capture_index=vb_cap_idx,
            speaker_output_index=spk_out_idx,
            sessions=sessions,
        )
    finally:
        comtypes.CoUninitialize()


def set_master_volume(volume_pct: int | None = None, muted: bool | None = None) -> WindowsVolumeState:
    """Update Windows master speaker volume (0-100%) and/or mute state."""
    comtypes.CoInitialize()
    try:
        speaker = AudioUtilities.GetSpeakers()
        ep = speaker.EndpointVolume
        if volume_pct is not None:
            ep.SetMasterVolumeLevelScalar(max(0.0, min(1.0, volume_pct / 100.0)), None)
        if muted is not None:
            ep.SetMute(1 if muted else 0, None)
    finally:
        comtypes.CoUninitialize()
    return get_windows_volume_state()


def set_session_volume(pid: int, volume_pct: int | None = None, muted: bool | None = None) -> WindowsVolumeState:
    """Update a specific application's Windows audio session volume or mute state."""
    comtypes.CoInitialize()
    try:
        for sess in AudioUtilities.GetAllSessions():
            sess_pid = int(getattr(sess, "ProcessId", 0) or 0)
            if sess_pid == pid:
                vol_iface = sess.SimpleAudioVolume
                if volume_pct is not None:
                    vol_iface.SetMasterVolume(max(0.0, min(1.0, volume_pct / 100.0)), None)
                if muted is not None:
                    vol_iface.SetMute(1 if muted else 0, None)
                break
    finally:
        comtypes.CoUninitialize()
    return get_windows_volume_state()


def sync_equalizer_apo_config(config: EnhancementConfig, bands: Sequence[EQBandConfig]) -> tuple[bool, str]:
    """Write Equalizer APO config.txt with Preamp boost and parametric EQ if APO is installed."""
    if not _apo_installed():
        return False, f"Equalizer APO not found at {APO_CONFIG_PATH.parent}"

    type_map = {
        "peaking": "PK",
        "low_shelf": "LSC",
        "high_shelf": "HSC",
        "low_pass": "LP",
        "high_pass": "HP",
    }
    lines = [
        "# Auto-generated by SONIQ AI Speech & Audio Control Plane",
        f"Preamp: {config.volume_boost_db:+.1f} dB",
    ]
    for b in bands[:24]:
        if not b.enabled:
            continue
        code = type_map.get(b.filter_type, "PK")
        if b.filter_type in {"low_pass", "high_pass"}:
            lines.append(f"Filter: ON {code} Fc {b.freq_hz:.1f} Hz")
        else:
            lines.append(f"Filter: ON {code} Fc {b.freq_hz:.1f} Hz Gain {b.gain_db:+.2f} dB Q {b.q:.2f}")

    try:
        APO_CONFIG_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return True, str(APO_CONFIG_PATH)
    except PermissionError as exc:
        return False, f"Permission denied writing {APO_CONFIG_PATH}: {exc}"


def launch_vbcable_installer(download_dir: Path) -> tuple[str, str]:
    """Download signed VB-Audio Virtual Cable driver pack if needed and launch elevated setup."""
    download_dir.mkdir(parents=True, exist_ok=True)
    ext_dir = download_dir / "vbcable"
    setup_exe = ext_dir / "VBCABLE_Setup_x64.exe"
    if not setup_exe.exists():
        zip_path = download_dir / "VBCABLE_Driver_Pack46.zip"
        if not zip_path.exists():
            req = urllib.request.Request(
                "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip",
                headers={"User-Agent": "curl/8.4.0"},
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                zip_path.write_bytes(resp.read())
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(ext_dir)

    if not setup_exe.exists():
        raise FileNotFoundError(f"Setup executable missing in {ext_dir}")

    ret = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", str(setup_exe), None, str(ext_dir), 1
    )
    if int(ret) <= 32:
        subprocess.Popen(["explorer.exe", str(ext_dir.parent.parent.parent)])
        return "manual_required", str(setup_exe)
    return "launched", str(setup_exe)
