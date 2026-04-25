# ParametricAutomation Convert GIF to MP4

Streamlit app to upload GIFs in bulk and convert them to social-ready MP4 files.

## Setup (uv)

```bash
cd "/Users/jwu/Library/CloudStorage/Dropbox/PLAY/Parametric Design-Petr Van Blokman/ParametricAutomation_ConvertGiftoMp4"
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt
streamlit run app.py
```

## Notes

- Uploads are stored in `data/uploads` and outputs in `data/outputs`.
- Set concurrency with `CONCURRENCY=4 streamlit run app.py`.
