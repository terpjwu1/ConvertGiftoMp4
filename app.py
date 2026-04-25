import os
import re
import time
import uuid
import threading
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import streamlit as st
import imageio_ffmpeg

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
OUTPUT_DIR = DATA_DIR / "outputs"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

CONCURRENCY = int(os.environ.get("CONCURRENCY", "2"))
EXECUTOR = ThreadPoolExecutor(max_workers=CONCURRENCY)
LOCK = threading.Lock()
JOBS = {}


ENCODER = os.environ.get("ENCODER", "auto")  # auto|videotoolbox|x264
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


@dataclass
class Job:
    job_id: str
    original_name: str
    input_path: Path
    output_path: Path
    preset: str
    status: str = "queued"
    progress: int = 0
    error: str = ""
    created_at: float = field(default_factory=time.time)


def sanitize_basename(name: str) -> str:
    base = Path(name).stem
    base = re.sub(r"[^a-zA-Z0-9_-]", "_", base)[:60]
    return base or "gif"


def get_duration_seconds(path: Path) -> float:
    ffprobe = getattr(imageio_ffmpeg, "get_ffprobe_exe", None)
    if callable(ffprobe):
        probe_exe = ffprobe()
        result = subprocess.run(
            [
                probe_exe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "format=duration",
                "-of",
                "default=nk=1:nw=1",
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


def convert_gif_to_mp4(job: Job) -> None:
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    duration = get_duration_seconds(job.input_path)
    preset = PRESETS.get(job.preset, PRESETS["square"])

    use_vt = ENCODER in {"auto", "videotoolbox"} and sys.platform == "darwin"

    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(job.input_path),
        "-vf",
        preset["filter"],
        "-movflags",
        "faststart",
        "-pix_fmt",
        "yuv420p",
        "-r",
        "30",
    ]

    if use_vt:
        cmd += [
            "-c:v",
            "h264_videotoolbox",
            "-b:v",
            VT_BITRATE,
        ]
    else:
        cmd += [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
        ]

    cmd += [
        "-progress",
        "pipe:1",
        "-nostats",
        str(job.output_path),
    ]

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
        if line.startswith("out_time_ms=") and duration > 0:
            try:
                out_time_ms = int(line.split("=", 1)[1])
            except ValueError:
                continue
            percent = min(99, int(out_time_ms / (duration * 1_000_000) * 100))
            with LOCK:
                job.progress = max(job.progress, percent)
        if line.startswith("progress=") and "end" in line:
            with LOCK:
                job.progress = max(job.progress, 99)

    process.wait()

    if process.returncode != 0:
        raise RuntimeError("ffmpeg failed during conversion.")


def run_job(job_id: str) -> None:
    with LOCK:
        job = JOBS[job_id]
        job.status = "converting"
        job.progress = 0

    try:
        convert_gif_to_mp4(job)
        with LOCK:
            job.status = "done"
            job.progress = 100
    except Exception as exc:  # noqa: BLE001
        with LOCK:
            job.status = "error"
            job.error = str(exc)


def submit_job(uploaded_file, preset: str) -> Job:
    base = sanitize_basename(uploaded_file.name)
    unique = uuid.uuid4().hex
    input_path = UPLOAD_DIR / f"{base}-{unique}.gif"
    output_path = OUTPUT_DIR / f"{base}-{unique}.mp4"

    with open(input_path, "wb") as handle:
        handle.write(uploaded_file.getbuffer())

    job = Job(
        job_id=str(uuid.uuid4()),
        original_name=uploaded_file.name,
        input_path=input_path,
        output_path=output_path,
        preset=preset,
    )

    with LOCK:
        JOBS[job.job_id] = job

    EXECUTOR.submit(run_job, job.job_id)
    return job


def get_jobs():
    with LOCK:
        jobs = list(JOBS.values())
    return sorted(jobs, key=lambda item: item.created_at, reverse=True)


def count_status(status: str) -> int:
    with LOCK:
        return sum(1 for job in JOBS.values() if job.status == status)


def group_jobs(jobs):
    return {
        "converting": [job for job in jobs if job.status == "converting"],
        "queued": [job for job in jobs if job.status == "queued"],
        "done": [job for job in jobs if job.status == "done"],
        "error": [job for job in jobs if job.status == "error"],
    }


def infer_original_name(path: Path) -> str:
    stem = path.stem.rsplit("-", 1)[0]
    return f"{stem}.gif"


def hydrate_jobs_from_disk() -> None:
    with LOCK:
        if JOBS:
            return

        outputs_by_stem = {path.stem: path for path in OUTPUT_DIR.glob("*.mp4")}

        for input_path in sorted(UPLOAD_DIR.glob("*.gif")):
            output_path = outputs_by_stem.get(input_path.stem, OUTPUT_DIR / f"{input_path.stem}.mp4")
            status = "done" if output_path.exists() else "error"
            error = "" if status == "done" else "Converted MP4 not found on disk."

            JOBS[input_path.stem] = Job(
                job_id=input_path.stem,
                original_name=infer_original_name(input_path),
                input_path=input_path,
                output_path=output_path,
                preset="original",
                status=status,
                progress=100 if status == "done" else 0,
                error=error,
                created_at=input_path.stat().st_mtime,
            )


def inject_styles() -> None:
    st.markdown(
        """
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Serif+Display&family=Space+Grotesk:wght@400;500;600;700&display=swap');

:root {
  --ink: #141517;
  --muted: #4b5563;
  --accent: #f97316;
  --accent-soft: #ffe1cc;
  --card: rgba(255, 255, 255, 0.94);
  --border: rgba(17, 24, 39, 0.14);
  --shadow: 0 20px 40px rgba(16, 20, 40, 0.12);
  --bg: #f6efe6;
}

html, body, [class*="css"] {
  font-family: 'Space Grotesk', sans-serif;
  color: var(--ink);
}

.stApp {
  background: radial-gradient(circle at top, #fff3e3 0%, #f7efe5 52%, #efe1d3 100%);
  color: var(--ink);
}

h1, h2, h3, h4, h5, h6 {
  color: var(--ink);
}

a, a:visited {
  color: #0f4c81;
}

a:hover {
  color: #0b3b66;
}

div[data-testid="stMarkdownContainer"] p,
div[data-testid="stMarkdownContainer"] li,
div[data-testid="stMarkdownContainer"] strong {
  color: var(--ink) !important;
}

label,
label[data-testid="stWidgetLabel"] {
  color: var(--ink) !important;
  font-weight: 600;
}

div[data-testid="stCaptionContainer"] p,
div[data-testid="stCaptionContainer"] span {
  color: var(--muted) !important;
}

div[data-baseweb="select"] > div,
div[data-testid="stFileUploaderDropzone"],
input,
textarea {
  background: #fff !important;
  color: var(--ink) !important;
  border: 1px solid var(--border) !important;
  border-radius: 12px !important;
}

div[data-testid="stFileUploaderDropzone"] p,
div[data-testid="stFileUploaderDropzone"] span {
  color: var(--ink) !important;
}

div.stButton > button {
  background: var(--ink) !important;
  color: #fff !important;
  border: none;
  border-radius: 999px;
  padding: 0.6rem 1.1rem;
  font-weight: 600;
}

div.stButton > button:hover {
  background: #1f2937 !important;
}

div.stButton > button:disabled {
  background: #d1d5db !important;
  color: #4b5563 !important;
}

div[data-testid="stAlert"] {
  color: var(--ink) !important;
  border-radius: 14px;
}

.hero {
  background: var(--card);
  border-radius: 24px;
  padding: 28px;
  border: 1px solid var(--border);
  box-shadow: var(--shadow);
  margin-bottom: 20px;
}

.hero h1 {
  font-family: 'DM Serif Display', serif;
  font-size: 42px;
  margin: 0 0 8px;
}

.hero p {
  margin: 0;
  color: var(--muted);
  font-size: 16px;
  line-height: 1.6;
}

.kpi {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 12px;
  margin-top: 18px;
}

.kpi-card {
  background: #fff;
  border-radius: 16px;
  padding: 14px 16px;
  border: 1px solid var(--border);
}

.kpi-card span {
  font-size: 26px;
  font-weight: 700;
}

.kpi-card p {
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 13px;
}

.section-card {
  background: var(--card);
  border-radius: 20px;
  padding: 20px;
  border: 1px solid var(--border);
  box-shadow: var(--shadow);
  margin-bottom: 20px;
}

.section-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}

.section-heading h3 {
  margin: 0;
}

.section-heading p {
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 14px;
}

.badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.badge.queued { background: #fff2d8; color: #8a4b00; }
.badge.converting { background: #e7f4ff; color: #0c4c8a; }
.badge.done { background: #e3f7e9; color: #0a5b2b; }
.badge.error { background: #ffe2e2; color: #8a1c1c; }

.job-card {
  background: #fff;
  border-radius: 16px;
  padding: 14px 16px;
  border: 1px solid var(--border);
  margin-bottom: 12px;
}

.job-meta {
  color: var(--muted);
  font-size: 13px;
}

.workflow {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-top: 18px;
}

.workflow-card {
  background: #fff;
  border-radius: 18px;
  padding: 16px;
  border: 1px solid var(--border);
}

.workflow-card strong {
  display: block;
  font-size: 14px;
  margin-bottom: 4px;
}

.workflow-card p {
  margin: 0;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.5;
}

.eyebrow {
  text-transform: uppercase;
  letter-spacing: 0.24em;
  font-size: 12px;
  color: #5f6670;
  margin: 0 0 8px;
}

.subtle-list {
  margin: 0;
  padding-left: 18px;
  color: var(--muted);
}

.subtle-list li {
  margin-bottom: 6px;
}

@media (max-width: 900px) {
  .workflow {
    grid-template-columns: 1fr;
  }
}
</style>
""",
        unsafe_allow_html=True,
    )


def render_header(counts: dict[str, int]) -> None:
    st.markdown(
        f"""
<div class="hero">
  <p class="eyebrow">Bulk GIF Converter</p>
  <h1>Drop GIFs. Get social-ready MP4s.</h1>
  <p>Upload once, let the converter run, and review finished MP4s inline before you download. Built for a fast social-post workflow instead of a raw ffmpeg screen.</p>
  <div class="kpi">
    <div class="kpi-card">
      <span>{counts["converting"]}</span>
      <p>Active conversions</p>
    </div>
    <div class="kpi-card">
      <span>{counts["queued"]}</span>
      <p>Queued</p>
    </div>
    <div class="kpi-card">
      <span>{counts["done"]}</span>
      <p>Ready to review</p>
    </div>
    <div class="kpi-card">
      <span>{counts["error"]}</span>
      <p>Needs attention</p>
    </div>
  </div>
  <div class="workflow">
    <div class="workflow-card">
      <strong>1. Upload your GIFs</strong>
      <p>Add one file or a batch. Each file queues automatically as soon as Streamlit receives it.</p>
    </div>
    <div class="workflow-card">
      <strong>2. Track conversion</strong>
      <p>Watch live progress for active jobs without hunting through completed history.</p>
    </div>
    <div class="workflow-card">
      <strong>3. Review and download</strong>
      <p>Finished MP4s stay visible on the page with preview players and download buttons.</p>
    </div>
  </div>
</div>
""",
        unsafe_allow_html=True,
    )


def render_section_heading(title: str, description: str, count: int) -> None:
    st.markdown(
        f"""
<div class="section-heading">
  <div>
    <h3>{title}</h3>
    <p>{description}</p>
  </div>
  <span class="badge done">{count} item{'s' if count != 1 else ''}</span>
</div>
""",
        unsafe_allow_html=True,
    )


def render_jobs(jobs, empty_message: str) -> None:
    if not jobs:
        st.info(empty_message)
        return

    for job in jobs:
        st.markdown("<div class='job-card'>", unsafe_allow_html=True)
        col1, col2 = st.columns([3, 1])
        with col1:
            st.markdown(f"**{job.original_name}**")
            st.markdown(
                f"<span class='badge {job.status}'>{job.status}</span> <span class='job-meta'>Preset: {job.preset} · Added {datetime.fromtimestamp(job.created_at).strftime('%b %d, %I:%M %p')}</span>",
                unsafe_allow_html=True,
            )
            if job.status == "converting":
                st.progress(job.progress)
            elif job.status == "queued":
                st.progress(0)
            elif job.status == "done" and job.output_path.exists():
                st.video(str(job.output_path))
            elif job.status == "error":
                st.error(job.error or "Conversion failed.")
        with col2:
            if job.status == "done" and job.output_path.exists():
                with open(job.output_path, "rb") as handle:
                    st.download_button(
                        "Download",
                        data=handle.read(),
                        file_name=f"{Path(job.original_name).stem}.mp4",
                        mime="video/mp4",
                        key=f"download-{job.job_id}",
                    )
            elif job.status == "converting":
                st.write("Converting...")
            elif job.status == "queued":
                st.write("Queued")
            elif job.status == "error":
                st.write("Check issue")
        st.markdown("</div>", unsafe_allow_html=True)


def main() -> None:
    st.set_page_config(page_title="GIF to MP4 Social Converter", layout="wide")
    if "queued_files" not in st.session_state:
        st.session_state.queued_files = set()
    if "notified_jobs" not in st.session_state:
        st.session_state.notified_jobs = set()
    hydrate_jobs_from_disk()
    inject_styles()

    jobs = get_jobs()
    counts = {
        "converting": sum(1 for job in jobs if job.status == "converting"),
        "queued": sum(1 for job in jobs if job.status == "queued"),
        "done": sum(1 for job in jobs if job.status == "done"),
        "error": sum(1 for job in jobs if job.status == "error"),
    }
    render_header(counts)

    st.markdown("<div class='section-card'>", unsafe_allow_html=True)
    left, right = st.columns([1.35, 1], gap="large")
    with left:
        st.subheader("Upload GIFs")
        preset_label = st.selectbox(
            "Social preset",
            options=list(PRESETS.keys()),
            format_func=lambda key: PRESETS[key]["label"],
        )
        st.caption("Square fits Instagram feeds. Landscape is tuned for LinkedIn. Original keeps the source aspect ratio and caps width at 1080.")

        uploads = st.file_uploader(
            "Drop GIFs here",
            type=["gif"],
            accept_multiple_files=True,
            help="You can upload multiple GIFs at once.",
        )

        st.markdown(
            "Files begin converting immediately after upload. Keep this tab open if you want live progress updates.",
        )
    with right:
        st.markdown("#### Output at a glance")
        st.markdown(
            """
<ul class="subtle-list">
  <li>H.264 MP4 output with fast-start enabled</li>
  <li>30 fps export for social posting workflows</li>
  <li>Inline preview appears as soon as conversion finishes</li>
  <li>Uploads and outputs stay local in the <code>data/</code> folder</li>
</ul>
""",
            unsafe_allow_html=True,
        )
        if counts["done"]:
            st.success(f"{counts['done']} finished file(s) are ready below.")
        elif counts["converting"] or counts["queued"]:
            st.info("Your active jobs will move into the Ready to review section automatically.")
        else:
            st.info("Start with one GIF to test the format, then upload in bulk once the output looks right.")

    if uploads:
        newly_queued = []
        for uploaded_file in uploads:
            key = f"{uploaded_file.name}:{uploaded_file.size}"
            if key in st.session_state.queued_files:
                continue
            job = submit_job(uploaded_file, preset_label)
            st.session_state.queued_files.add(key)
            newly_queued.append(job)

        if newly_queued:
            st.success(f"Queued {len(newly_queued)} file(s) for conversion.")

    st.markdown("</div>", unsafe_allow_html=True)

    jobs = get_jobs()
    groups = group_jobs(jobs)

    st.markdown("<div class='section-card'>", unsafe_allow_html=True)
    st.markdown(
        """
<div class="section-heading">
  <div>
    <h3>Live queue</h3>
    <p>Active and waiting conversions stay here so finished files do not bury the work in progress.</p>
  </div>
</div>
""",
        unsafe_allow_html=True,
    )
    controls = st.columns([1, 3])
    with controls[0]:
        auto_refresh = st.checkbox("Live refresh", value=True)
    with controls[1]:
        st.caption(f"Last refreshed {datetime.now().strftime('%I:%M:%S %p')}")

    render_jobs(
        groups["converting"] + groups["queued"],
        "No active conversions right now. New uploads will appear here first.",
    )
    st.markdown("</div>", unsafe_allow_html=True)

    st.markdown("<div class='section-card'>", unsafe_allow_html=True)
    render_section_heading(
        "Ready to review",
        "Finished MP4s stay visible here with inline preview and download controls.",
        len(groups["done"]),
    )
    render_jobs(
        groups["done"],
        "No completed MP4s yet. Converted files will appear here automatically.",
    )
    st.markdown("</div>", unsafe_allow_html=True)

    st.markdown("<div class='section-card'>", unsafe_allow_html=True)
    render_section_heading(
        "Needs attention",
        "Only failed or incomplete conversions show up here so problems are isolated from successful output.",
        len(groups["error"]),
    )
    render_jobs(
        groups["error"],
        "No failed conversions detected.",
    )
    st.markdown("</div>", unsafe_allow_html=True)

    st.caption(
        "Files stay on this machine until you delete them from the data folder. Output is H.264 at 30fps and optimized for fast start."
    )

    for job in jobs:
        if job.status == "done" and job.job_id not in st.session_state.notified_jobs:
            st.success(
                f"Conversion succeeded: {job.output_path} (file: {Path(job.original_name).stem}.mp4)"
            )
            st.session_state.notified_jobs.add(job.job_id)

    if auto_refresh and (counts["converting"] or counts["queued"]):
        time.sleep(2)
        st.rerun()


if __name__ == "__main__":
    main()
