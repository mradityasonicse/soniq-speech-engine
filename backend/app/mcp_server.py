"""Model Context Protocol (MCP) Server for SONIQ Local AI Speech Enhancement."""

from __future__ import annotations

from pathlib import Path

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:  # pragma: no cover - mcp < 2.0 fallback
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[no-redef]

from app.benchmarks.suite import run_benchmark_suite
from app.dsp.live_device import list_host_audio_devices
from app.dsp.media_pipeline import audit_media_file, compute_video_stream_sha256, process_media_file
from app.models import EQPresetName, EnhancementConfig, RoutingMode, SpatialMode

mcp = MCPServer("soniq-speech-engine")


@mcp.tool()
def audit_media(file_path: str) -> dict:
    """Run Step 1 Diagnostic Acoustic Audit on an audio or video file."""
    result = audit_media_file(Path(file_path))
    return result.model_dump()


@mcp.tool()
def enhance_media(
    file_path: str,
    output_dir: str = "",
    mode: RoutingMode = "auto",
    alpha_blend: float = 0.80,
    eq_preset: EQPresetName = "broadcast_voice",
    spatial_mode: SpatialMode = "stereo",
    target_lufs: float = -16.0,
) -> dict:
    """Enhance an audio/video file with neural masking, BWE/dereverb, SONIQ EQ, LUFS normalization, and bit-exact MP4/MOV copy."""
    src = Path(file_path)
    out = Path(output_dir) if output_dir else src.parent / "soniq_output"
    cfg = EnhancementConfig(
        mode=mode,
        alpha_blend=alpha_blend,
        eq_preset=eq_preset,
        spatial_mode=spatial_mode,
        target_lufs=target_lufs,
    )
    res = process_media_file(src, out, cfg)
    return res.model_dump()


@mcp.tool()
def verify_video_bit_exact(original_path: str, enhanced_path: str) -> dict:
    """Cryptographically verify zero video generation loss via elementary video stream SHA-256."""
    h1 = compute_video_stream_sha256(Path(original_path))
    h2 = compute_video_stream_sha256(Path(enhanced_path))
    return {
        "original_sha256": h1,
        "enhanced_sha256": h2,
        "bit_exact_match": bool(h1 and h1 == h2),
    }


@mcp.tool()
def list_audio_devices() -> list[dict]:
    """List Windows host audio input/output devices (WASAPI/WDM/MME)."""
    return [d.model_dump() for d in list_host_audio_devices()]


@mcp.tool()
def run_speech_benchmark() -> dict:
    """Run the Defect-Split & Bit-Exact Video Stream-Copy benchmark suite."""
    return run_benchmark_suite().model_dump()


if __name__ == "__main__":
    mcp.run()
