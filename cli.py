"""CLI entry point: convertmp4 <file_or_folder> [--preset square|landscape|original]"""

import argparse
import sys
from pathlib import Path
from urllib.parse import unquote

from converter import PRESETS, convert

OUTPUT_DIR = Path.home() / "Downloads" / "mp4Output"


def convert_one(src: Path, preset: str) -> bool:
    """Convert a single GIF. Returns True if converted, False if skipped."""
    dst = OUTPUT_DIR / src.with_suffix(".mp4").name
    if dst.exists():
        print(f"   Skipped (already exists): {dst.name}")
        return False

    preset_label = PRESETS[preset]["label"]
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

    convert(src, dst, preset=preset, on_progress=show_progress)
    print(f"\n   Done: {dst}")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="convertmp4",
        description="Convert GIF(s) to social-ready MP4s. Pass a file or a folder.",
    )
    parser.add_argument("path", help="Path to a GIF file or a folder of GIFs.")
    parser.add_argument(
        "--preset",
        choices=list(PRESETS.keys()),
        default="original",
        help="Output sizing preset (default: original).",
    )
    args = parser.parse_args()

    raw = unquote(args.path)  # decode %20 → spaces, etc.
    # Auto-fix missing leading slash (e.g. "Users/jwu/..." → "/Users/jwu/...")
    if raw.startswith("Users/"):
        raw = "/" + raw
    target = Path(raw).resolve()

    if not target.exists():
        print(f"Error: not found: {target}", file=sys.stderr)
        sys.exit(1)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    if target.is_dir():
        gifs = sorted(target.glob("*.gif"))
        if not gifs:
            print(f"No .gif files found in {target}", file=sys.stderr)
            sys.exit(1)
        print(f"Found {len(gifs)} GIF(s) in {target}\n")
        converted, skipped, failed = 0, 0, 0
        for gif in gifs:
            try:
                if convert_one(gif, args.preset):
                    converted += 1
                else:
                    skipped += 1
            except RuntimeError as exc:
                print(f"\n   Error: {exc}", file=sys.stderr)
                failed += 1
            print()
        print(f"Done: {converted} converted, {skipped} skipped, {failed} failed")
    else:
        if not target.suffix.lower() == ".gif":
            print(f"Warning: {target.name} is not a .gif file, attempting anyway.", file=sys.stderr)
        try:
            convert_one(target, args.preset)
        except RuntimeError as exc:
            print(f"\nError: {exc}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
