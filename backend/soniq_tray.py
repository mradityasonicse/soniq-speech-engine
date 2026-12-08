"""SONIQ Windows System Tray Volume Booster & EQ Controller."""

from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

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
    """System tray controller managing Windows master volume and Equalizer APO sync."""

    def __init__(self) -> None:
        self.config = EnhancementConfig(volume_boost_db=6.0, eq_preset="broadcast_voice")

    def apply_boost(self, boost_db: float) -> None:
        self.config.volume_boost_db = boost_db
        if boost_db > 0:
            set_master_volume(volume_pct=100, muted=False)
        bands = get_eq_preset_bands(self.config.eq_preset)
        sync_equalizer_apo_config(self.config, bands)

    def apply_eq(self, preset: EQPresetName) -> None:
        self.config.eq_preset = preset
        bands = get_eq_preset_bands(preset)
        sync_equalizer_apo_config(self.config, bands)

    def build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem(
                "Volume Boost (APO)",
                pystray.Menu(
                    pystray.MenuItem("100% Standard (+0 dB)", lambda: self.apply_boost(0.0)),
                    pystray.MenuItem("150% Clear (+3.5 dB)", lambda: self.apply_boost(3.5)),
                    pystray.MenuItem("200% Loud (+6.0 dB)", lambda: self.apply_boost(6.0)),
                    pystray.MenuItem("300% Max (+12.0 dB)", lambda: self.apply_boost(12.0)),
                    pystray.MenuItem("400% Extreme (+18.0 dB)", lambda: self.apply_boost(18.0)),
                    pystray.MenuItem("500% Super (+24.0 dB)", lambda: self.apply_boost(24.0)),
                    pystray.MenuItem("ULTRA MAX (+30.0 dB)", lambda: self.apply_boost(30.0)),
                ),
            ),
            pystray.MenuItem(
                "EQ Profile",
                pystray.Menu(
                    pystray.MenuItem("Broadcast Voice", lambda: self.apply_eq("broadcast_voice")),
                    pystray.MenuItem("Harman 2018 Over-Ear", lambda: self.apply_eq("harman_over_ear")),
                    pystray.MenuItem("Harman 2018 In-Ear", lambda: self.apply_eq("harman_in_ear")),
                    pystray.MenuItem("Flat Reference", lambda: self.apply_eq("flat")),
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
