# Convert GIF to MP4

Convert GIFs to social-ready MP4s (H.264, 30 fps, fast-start). Available as a CLI tool or a Streamlit web app.

## CLI Usage

```bash
convert-mp4 path/to/animation.gif
```

The MP4 is saved next to the source file. Presets for common social formats:

```bash
convert-mp4 file.gif --preset square      # 1080x1080 (Instagram)
convert-mp4 file.gif --preset landscape   # 1920x1080 (LinkedIn)
convert-mp4 file.gif --preset original    # Original aspect, max width 1080 (default)
```

## Setup

Requires Python 3.9+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/terpjwu1/ConvertGiftoMp4.git
cd ConvertGiftoMp4
uv pip install -e .
```

To make `convert-mp4` available globally, create a wrapper script on your PATH:

```bash
cat > /usr/local/bin/convert-mp4 << 'EOF'
#!/bin/bash
exec uv run --project /path/to/ConvertGiftoMp4 convertmp4 "$@"
EOF
chmod +x /usr/local/bin/convert-mp4
```

## Web App

For bulk conversions with drag-and-drop and live progress:

```bash
uv run streamlit run app.py
```

Uploads are stored in `data/uploads` and outputs in `data/outputs`. Set concurrency with `CONCURRENCY=4`.
