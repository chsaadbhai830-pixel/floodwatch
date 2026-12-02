"""Local API and static web app for the Rescue FYP dashboard."""
import json
import logging
import os
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from time import sleep
from uuid import UUID, uuid4

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .video import MAX_SECONDS, VideoError, analyze_video, ffmpeg_path, load_model

ROOT = Path(__file__).resolve().parents[1]
STORAGE = Path(os.getenv("RESCUE_STORAGE", ROOT / "runs")).resolve()
MODEL = Path(os.getenv("RESCUE_MODEL", ROOT / "models" / "flood_human_yolo26n_best.pt"))
DEMO = ROOT / "demo" / "sample.mp4"
MAX_BYTES = 100 * 1024 * 1024
EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}
LOGGER = logging.getLogger(__name__)
status_file_lock = threading.Lock()
slots = threading.BoundedSemaphore(2)
model = None
model_state = {"status": "loading", "message": "Loading the trained model"}
executor = None


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def init_model():
    global model, model_state
    try:
        if not MODEL.is_file():
            raise FileNotFoundError(MODEL)
        ffmpeg_path()
        model = load_model(MODEL)
        model_state = {"status": "ready", "message": "YOLO26n ready"}
    except Exception:
        LOGGER.exception("Model startup failed")
        model_state = {"status": "error", "message": (
            "The trained model could not load. Check the model file and start-up log."
        )}


def persist(directory, job):
    pending = directory / "status.tmp"
    target = directory / "status.json"
    # Windows can block replacement while a status request has the file open.
    with status_file_lock:
        pending.write_text(json.dumps(job), encoding="utf-8")
        for attempt in range(6):
            try:
                pending.replace(target)
                return
            except PermissionError:
                if attempt == 5:
                    raise
                sleep(0.05)


def read_job(directory):
    try:
        with status_file_lock:
            status = (directory / "status.json").read_text(encoding="utf-8")
    except FileNotFoundError:
        raise HTTPException(404, "This analysis was not found.") from None
    return json.loads(status)


@asynccontextmanager
async def lifespan(_app):
    global executor, model_state
    STORAGE.mkdir(parents=True, exist_ok=True)
    for path in STORAGE.glob("*/status.json"):
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
            if job.get("status") in {"queued", "processing"}:
                job.update(status="failed", stage="Interrupted", error="The app restarted. Run the video again.")
                persist(path.parent, job)
        except (ValueError, OSError):
            LOGGER.warning("Unable to read a prior analysis record: %s", path.parent.name)
    model_state = {"status": "loading", "message": "Loading the trained model"}
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rescue")
    executor.submit(init_model)
    yield
    executor.shutdown(wait=True)


app = FastAPI(title="Rescue Dashboard", version="1.0", lifespan=lifespan)
frontend_origins = [
    origin.strip().rstrip("/")
    for origin in os.getenv("RESCUE_FRONTEND_ORIGINS", "").split(",")
    if origin.strip()
]
if frontend_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=frontend_origins,
        allow_methods=["GET", "POST"],
    )


@app.get("/api/health")
def health():
    return {**model_state, "sample_available": DEMO.is_file(),
            "max_upload_mb": MAX_BYTES // 1024**2, "max_duration_seconds": MAX_SECONDS}


def run_job(directory, source, job):
    def update(**values):
        job.update(**values)
        persist(directory, job)

    def progress(stage, frames=0, total=0):
        update(status="processing", stage=stage, frames_processed=frames, frames_total=total)

    try:
        summary = analyze_video(source, directory, model, job["confidence"], progress)
        update(status="complete", stage="Complete", summary=summary, completed_at=utc_now())
    except VideoError as exc:
        update(status="failed", stage="Could not finish", error=str(exc))
    except Exception:
        LOGGER.exception("Video analysis failed for %s", job["id"])
        update(status="failed", stage="Could not finish", error="Analysis failed. Check the server log, then try again.")
    finally:
        try:
            if source.parent == directory:
                source.unlink(missing_ok=True)
        finally:
            slots.release()


def submit(filename, confidence, source_file=None):
    if model_state["status"] != "ready":
        raise HTTPException(503, model_state["message"])
    name = filename.replace("\\", "/").split("/")[-1][:180]
    suffix = Path(name).suffix.lower()
    if suffix not in EXTENSIONS:
        raise HTTPException(415, "Choose an MP4, MOV, AVI, MKV, WebM or M4V video.")
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Two clips are already queued. Try again when one finishes.")
    job_id = uuid4()
    directory = STORAGE / str(job_id)
    try:
        directory.mkdir()
        source = DEMO
        if source_file is not None:
            source = directory / f"upload{suffix}"
            total = 0
            with source.open("wb") as out:
                while data := source_file.read(1024 * 1024):
                    total += len(data)
                    if total > MAX_BYTES:
                        raise HTTPException(413, "Choose a video that is 100 MB or smaller.")
                    out.write(data)
            if not total:
                raise HTTPException(400, "This video file is empty.")
        job = {
            "id": str(job_id), "filename": name, "confidence": confidence, "sample": source_file is None,
            "status": "queued", "stage": "Waiting to start", "frames_processed": 0,
            "frames_total": 0, "created_at": utc_now(),
        }
        persist(directory, job)
        response = dict(job)
        executor.submit(run_job, directory, source, job)
        return response
    except BaseException:
        slots.release()
        shutil.rmtree(directory, ignore_errors=True)
        raise


@app.post("/api/jobs", status_code=202)
def upload_job(file: UploadFile = File(...), confidence: float = Form(0.25, ge=0.1, le=0.8)):
    return submit(file.filename or "", confidence, file.file)


@app.post("/api/jobs/sample", status_code=202)
def sample_job(confidence: float = Form(0.25, ge=0.1, le=0.8)):
    if not DEMO.is_file():
        raise HTTPException(404, "The sample clip is unavailable.")
    return submit("Flood demo.mp4", confidence)


@app.get("/api/jobs/{job_id}")
def job_status(job_id: UUID):
    return read_job(STORAGE / str(job_id))


@app.get("/api/jobs/{job_id}/media/{kind}")
def job_video(job_id: UUID, kind: str, download: bool = False):
    if kind not in {"original", "annotated"}:
        raise HTTPException(404, "Video not found.")
    directory = STORAGE / str(job_id)
    job = read_job(directory)
    target = directory / f"{kind}.mp4"
    if job["status"] != "complete" or not target.is_file():
        raise HTTPException(404, "This video is not ready.")
    return FileResponse(
        target, media_type="video/mp4",
        filename=f"{Path(job['filename']).stem}-{kind}.mp4" if download else None,
    )


@app.get("/api/sample")
def sample_media():
    if not DEMO.is_file():
        raise HTTPException(404, "The sample clip is unavailable.")
    return FileResponse(DEMO, media_type="video/mp4")


frontend = ROOT / "frontend" / "dist"
if frontend.is_dir():
    app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
