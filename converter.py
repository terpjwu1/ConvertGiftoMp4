"""Core GIF-to-MP4 conversion logic, shared by CLI and Streamlit app."""

import os
import re
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg

ENCODER = os.environ.get("ENCODER", "auto")
VT_BITRATE = os.environ.get("VT_BITRATE", "6000k")

PRESETS = {
    "square": {
        "label": "Square 1080x1080 (Instagram)",
        "filter": "scale=1080:1080:force_original_aspect_ratio=decrease,pad=1080:1080:(ow-iw)/2:(oh-ih)/2:color=black",
    },
    "landscape": {
        "label": "Landscape 1920x1080 (LinkedIn)",
        "filter": "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=black",
    },
    "original": {
        "label": "Original aspect (max width 1080)",
        "filter": "scale=1080:-2:flags=lanczos",
    },
}


def get_duration_seconds(path: Path) -> float:
    ffprobe = getattr(imageio_ffmpeg, "get_ffprobe_exe", None)
    if callable(ffprobe):
        probe_exe = ffprobe()
        result = subprocess.run(
            [
                probe_exe,
                "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "format=duration",
                "-of", "default=nk=1:nw=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            try:
                return float(result.stdout.strip())
            except ValueError:
                return 0.0
        return 0.0

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    result = subprocess.run(
        [ffmpeg, "-i", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    match = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", result.stderr)
    if not match:
        return 0.0
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def convert(input_path: Path, output_path: Path, preset: str = "original",
            on_progress=None) -> None:
    """Convert a GIF to MP4.

    Args:
        input_path: Path to the source GIF.
        output_path: Path for the output MP4.
        preset: One of "square", "landscape", or "original".
        on_progress: Optional callback(percent: int) for progress updates.
    """
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    duration = get_duration_seconds(input_path)
    preset_cfg = PRESETS.get(preset, PRESETS["original"])

    use_vt = ENCODER in {"auto", "videotoolbox"} and sys.platform == "darwin"

    cmd = [
        ffmpeg,
        "-y",
        "-i", str(input_path),
        "-vf", preset_cfg["filter"],
        "-movflags", "faststart",
        "-pix_fmt", "yuv420p",
        "-r", "30",
    ]

    if use_vt:
        cmd += ["-c:v", "h264_videotoolbox", "-b:v", VT_BITRATE]
    else:
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]

    cmd += ["-progress", "pipe:1", "-nostats", str(output_path)]

    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    if process.stdout is None:
        raise RuntimeError("Failed to start ffmpeg process.")

    for line in process.stdout:
        line = line.strip()
        if line.startswith("out_time_ms=") and duration > 0 and on_progress:
            try:
                out_time_ms = int(line.split("=", 1)[1])
            except ValueError:
                continue
            percent = min(99, int(out_time_ms / (duration * 1_000_000) * 100))
            on_progress(percent)
        if line.startswith("progress=") and "end" in line and on_progress:
            on_progress(100)

    process.wait()

    if process.returncode != 0:
        raise RuntimeError("ffmpeg failed during conversion.")
