"""Video conversion and YOLO inference for the local Rescue Dashboard."""
import logging
import os
import shutil
import subprocess
from itertools import islice
from pathlib import Path
from time import perf_counter

LOGGER = logging.getLogger(__name__)
FPS = 12
MAX_SECONDS = 120
BATCH_SIZE = 4


class VideoError(Exception):
    """An error that the operator can fix or understand."""


def load_model(model_path):
    import torch
    from ultralytics import YOLO

    torch.set_num_threads(min(4, os.cpu_count() or 1))
    model = YOLO(str(model_path))
    if model.task != "detect":
        raise ValueError("Expected an object detection checkpoint")
    return model


def ffmpeg_path():
    system_path = shutil.which("ffmpeg")
    if system_path:
        return system_path
    from imageio_ffmpeg import get_ffmpeg_exe

    return get_ffmpeg_exe()


def prepare_video(source, target, ffmpeg):
    # Limit decode size, frame rate and duration before running the model.
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
        "-i", str(source), "-map", "0:v:0", "-an", "-sn", "-dn",
        "-t", str(MAX_SECONDS + 1), "-vf",
        f"scale=w='min(960,iw)':h='min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,fps={FPS}",
        "-c:v", "libx264", "-threads", "2", "-preset", "fast",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target),
    ]
    try:
        outcome = subprocess.run(command, capture_output=True, timeout=100)
    except subprocess.TimeoutExpired as exc:
        raise VideoError("Video preparation timed out. Try a shorter clip.") from exc
    if outcome.returncode:
        LOGGER.info("Input conversion failed: %s", outcome.stderr.decode(errors="replace")[-1200:])
        raise VideoError("This file could not be read as a video.")


def read_frames(capture):
    while True:
        ok, frame = capture.read()
        if not ok:
            return
        yield frame


def annotate(frame, result, cv2):
    boxes = result.boxes
    if boxes is None or not len(boxes):
        return 0

    coords = boxes.xyxy.cpu().tolist()
    scores = boxes.conf.cpu().tolist()
    height, width = frame.shape[:2]
    tint = (166, 244, 84)
    font = cv2.FONT_HERSHEY_SIMPLEX
    size = max(0.36, min(0.65, width / 1000))
    thickness = max(1, round(width / 420))
    labels = []
    for coordinates, confidence in zip(coords, scores):
        x1, y1, x2, y2 = map(int, coordinates)
        x1, x2 = max(0, x1), min(width - 1, x2)
        y1, y2 = max(0, y1), min(height - 1, y2)
        if x2 <= x1 or y2 <= y1:
            continue
        text = f"Person {confidence:.0%}"
        (text_width, text_height), baseline = cv2.getTextSize(text, font, size, 1)
        label_height = text_height + baseline + 6
        label_width = text_width + 8
        left = max(0, min(x1, width - label_width - 1))
        right = min(width - 1, left + label_width)
        top = max(0, y1 - label_height)
        for prior_left, prior_top, prior_right, prior_bottom, _, _ in reversed(labels):
            if left <= prior_right and right >= prior_left and top <= prior_bottom and top + label_height >= prior_top:
                top = max(0, prior_top - label_height - 2)
        labels.append((left, top, right, min(height - 1, top + label_height), text, text_height))
        cv2.rectangle(frame, (x1, y1), (x2, y2), tint, thickness)
    for left, top, right, bottom, text, text_height in labels:
        cv2.rectangle(frame, (left, top), (right, bottom), tint, cv2.FILLED)
        cv2.putText(frame, text, (left + 4, top + text_height + 3),
                    font, size, (18, 30, 16), 1, cv2.LINE_AA)
    return len(labels)


def analyze_video(source, directory, model, confidence, progress):
    import cv2

    cv2.setNumThreads(1)
    started = perf_counter()
    original = directory / "original.mp4"
    annotated = directory / "annotated.mp4"
    temporary = directory / "rendering.mp4"
    ffmpeg = ffmpeg_path()
    progress("Preparing video")
    prepare_video(source, original, ffmpeg)
    capture = cv2.VideoCapture(str(original))
    try:
        total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if not capture.isOpened() or min(total, width, height) <= 0:
            raise VideoError("This video contains no playable frames.")
        if total > FPS * MAX_SECONDS:
            raise VideoError(f"Choose a video that is {MAX_SECONDS} seconds or shorter.")

        command = [
            ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-pixel_format", "bgr24", "-video_size", f"{width}x{height}",
            "-framerate", str(FPS), "-i", "pipe:0", "-an",
            "-c:v", "libx264", "-threads", "2", "-preset", "fast",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(temporary),
        ]
        processed = detections = positive_frames = 0
        device = os.getenv("RESCUE_DEVICE", "cpu")
        frames = read_frames(capture)
        progress("Detecting people", 0, total)
        with (directory / "encoder.log").open("wb") as log, subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log,
        ) as encoder:
            try:
                while batch := list(islice(frames, BATCH_SIZE)):
                    results = model.predict(
                        source=batch, conf=confidence, imgsz=640, device=device,
                        verbose=False, save=False,
                    )
                    for frame, result in zip(batch, results, strict=True):
                        count = annotate(frame, result, cv2)
                        detections += count
                        positive_frames += int(count > 0)
                        encoder.stdin.write(frame.tobytes())
                        processed += 1
                    progress("Detecting people", processed, total)
                encoder.stdin.close()
                progress("Finishing video", processed, total)
                if encoder.wait(timeout=40):
                    raise VideoError("The processed video could not be encoded.")
            except BaseException:
                encoder.kill()
                encoder.wait()
                raise
        if not processed or not temporary.is_file() or temporary.stat().st_size == 0:
            raise VideoError("The analysis produced no playable video.")
        if processed != total:
            raise VideoError("The video ended unexpectedly. Try exporting the clip again.")
        temporary.replace(annotated)
        return {
            "frames": processed,
            "frames_with_detections": positive_frames,
            "detections": detections,
            "duration_seconds": round(processed / FPS, 2),
            "processing_seconds": round(perf_counter() - started, 2),
            "width": width,
            "height": height,
        }
    finally:
        capture.release()
        temporary.unlink(missing_ok=True)
