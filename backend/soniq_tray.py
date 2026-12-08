"""SONIQ Windows System Tray Volume Booster & EQ Controller."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
import webbrowser

from PIL import Image, ImageDraw
import pystray

from app.dsp.biquad_eq import get_eq_preset_bands
from app.dsp.windows_volume import (
    get_windows_volume_state,
    set_master_volume,
    sync_equalizer_apo_config,
)
from app.models import EQPresetName, EnhancementConfig

STUDIO_URL = "http://127.0.0.1:8765"


def _post_api(path: str, payload: dict | None = None) -> None:
    """Best-effort sync with the running local SONIQ FastAPI server."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else b""
    req = urllib.request.Request(
        f"{STUDIO_URL}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=2):
            pass
    except Exception:
        pass


def create_tray_icon_image(size: int = 64) -> Image.Image:
    """Render crisp cyan SONIQ equalizer icon for the Windows system tray."""
    img = Image.new("RGBA", (size, size), (9, 11, 14, 255))
    d = ImageDraw.Draw(img)
    pad = max(2, size // 12)
    d.rounded_rectangle(
        [pad, pad, size - pad - 1, size - pad - 1],
        radius=size // 5,
        fill=(16, 20, 26, 255),
        outline=(34, 211, 238, 255),
        width=max(2, size // 16),
    )
    cx, cy = size // 2, size // 2
    bw = max(4, size // 10)
    for ox, h in [(-0.25, 0.22), (0.0, 0.35), (0.25, 0.27)]:
        x0 = int(cx + ox * size - bw / 2)
        y0 = int(cy - h * size)
        y1 = int(cy + h * size)
        d.rounded_rectangle([x0, y0, x0 + bw, y1], radius=bw // 2, fill=(34, 211, 238, 255))
    return img


class SoniqTrayApp:
    """System tray controller synced to both the live SONIQ REST engine and Windows master audio."""

    def __init__(self) -> None:
        self.config = EnhancementConfig(
            mode="bypass",
            volume_boost_db=9.0,
            maximizer_intensity=0.55,
            bass_punch_db=2.5,
            clarity_boost_db=2.0,
            eq_preset="flat",
        )

    def start_boost(self) -> None:
        _post_api("/api/v1/live/system-boost/start", self.config.model_dump())

    def stop_boost(self) -> None:
        _post_api("/api/v1/live/stop")

    def apply_boost(self, boost_db: float) -> None:
        self.config.volume_boost_db = boost_db
        _post_api("/api/v1/live/config", self.config.model_dump())
        bands = get_eq_preset_bands(self.config.eq_preset)
        sync_equalizer_apo_config(self.config, bands)

    def apply_eq(self, preset: EQPresetName) -> None:
        self.config.eq_preset = preset
        _post_api("/api/v1/live/config", self.config.model_dump())
        bands = get_eq_preset_bands(preset)
        sync_equalizer_apo_config(self.config, bands)

    def build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem("Turn Boost ON", lambda: self.start_boost()),
            pystray.MenuItem("Turn Boost OFF", lambda: self.stop_boost()),
            pystray.MenuItem(
                "Volume Boost",
                pystray.Menu(
                    pystray.MenuItem("Original (+0 dB)", lambda: self.apply_boost(0.0)),
                    pystray.MenuItem("Smooth (+6.0 dB)", lambda: self.apply_boost(6.0)),
                    pystray.MenuItem("Clear (+9.0 dB)", lambda: self.apply_boost(9.0)),
                    pystray.MenuItem("Rich (+14.0 dB)", lambda: self.apply_boost(14.0)),
                    pystray.MenuItem("Power (+18.0 dB)", lambda: self.apply_boost(18.0)),
                    pystray.MenuItem("Max Smooth (+24.0 dB)", lambda: self.apply_boost(24.0)),
                ),
            ),
            pystray.MenuItem(
                "EQ Profile",
                pystray.Menu(
                    pystray.MenuItem("Flat Reference", lambda: self.apply_eq("flat")),
                    pystray.MenuItem("Broadcast Voice", lambda: self.apply_eq("broadcast_voice")),
                    pystray.MenuItem("Harman 2018 Over-Ear", lambda: self.apply_eq("harman_over_ear")),
                    pystray.MenuItem("Harman 2018 In-Ear", lambda: self.apply_eq("harman_in_ear")),
                ),
            ),
            pystray.MenuItem(
                "Windows Master Volume",
                pystray.Menu(
                    pystray.MenuItem("100%", lambda: set_master_volume(100, False)),
                    pystray.MenuItem("80%", lambda: set_master_volume(80, False)),
                    pystray.MenuItem("50%", lambda: set_master_volume(50, False)),
                    pystray.MenuItem("Mute", lambda: set_master_volume(None, True)),
                ),
            ),
            pystray.MenuItem("Open SONIQ Studio", lambda: webbrowser.open(STUDIO_URL)),
            pystray.MenuItem("Exit", lambda icon, _item: icon.stop()),
        )

    def run(self) -> None:
        state = get_windows_volume_state()
        title = f"SONIQ Booster ({state.master_device_name}: {state.master_volume_pct}%)"
        icon = pystray.Icon("soniq-booster", create_tray_icon_image(), title, self.build_menu())
        icon.run()


def main() -> int:
    parser = argparse.ArgumentParser(description="SONIQ Windows Tray Volume Booster")
    parser.add_argument("--headless-check", action="store_true", help="Verify menu/icon creation without GUI loop")
    args = parser.parse_args()

    app_tray = SoniqTrayApp()
    if args.headless_check:
        img = create_tray_icon_image()
        menu = app_tray.build_menu()
        state = get_windows_volume_state()
        print(f"TRAY_CHECK_OK icon={img.size} menu_items={len(menu.items)} device={state.master_device_name}")
        return 0

    app_tray.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
