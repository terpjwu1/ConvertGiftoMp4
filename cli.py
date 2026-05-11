"""CLI entry point: convertmp4 <file.gif> [--preset square|landscape|original]"""

import argparse
import sys
from pathlib import Path
from urllib.parse import unquote

from converter import PRESETS, convert


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="convertmp4",
        description="Convert a GIF to a social-ready MP4 (H.264, 30 fps, fast-start).",
    )
    parser.add_argument("file", help="Path to the GIF file to convert.")
    parser.add_argument(
        "--preset",
        choices=list(PRESETS.keys()),
        default="original",
        help="Output sizing preset (default: original).",
    )
    args = parser.parse_args()

    raw = unquote(args.file)  # decode %20 → spaces, etc.
    # Auto-fix missing leading slash (e.g. "Users/jwu/..." → "/Users/jwu/...")
    if raw.startswith("Users/"):
        raw = "/" + raw
    src = Path(raw).resolve()
    if not src.exists():
        print(f"Error: file not found: {src}", file=sys.stderr)
        sys.exit(1)
    if not src.suffix.lower() == ".gif":
        print(f"Warning: {src.name} is not a .gif file, attempting anyway.", file=sys.stderr)

    out_dir = Path.home() / "Downloads" / "mp4Output"
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / src.with_suffix(".mp4").name
    preset_label = PRESETS[args.preset]["label"]
    print(f"Converting: {src.name}")
    print(f"   Preset: {preset_label}")
    print(f"   Output: {dst}")

    last_pct = [-1]

    def show_progress(pct: int) -> None:
        if pct > last_pct[0]:
            last_pct[0] = pct
            bar_len = 30
            filled = int(bar_len * pct / 100)
            bar = "█" * filled + "░" * (bar_len - filled)
            print(f"\r   [{bar}] {pct:3d}%", end="", flush=True)

    try:
        convert(src, dst, preset=args.preset, on_progress=show_progress)
    except RuntimeError as exc:
        print(f"\nError: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"\n   Done: {dst}")


if __name__ == "__main__":
    main()
