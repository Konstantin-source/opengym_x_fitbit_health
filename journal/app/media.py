import io
import logging
from pathlib import Path
import shutil
import subprocess
import uuid
from PIL import Image, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

from app.config import settings

logger = logging.getLogger(__name__)

MAX_PHOTO_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_AUDIO_BYTES = 50 * 1024 * 1024  # 50 MB
DEFAULT_AUDIO_BITRATE = "24k"
DEFAULT_AUDIO_SAMPLE_RATE = 24000


def _ext_from_audio_mime(mime_type: str) -> str:
    m = (mime_type or "").lower()
    if "mp4" in m or "m4a" in m or "aac" in m:
        return "m4a"
    if "ogg" in m:
        return "ogg"
    if "wav" in m:
        return "wav"
    if "mpeg" in m or "mp3" in m:
        return "mp3"
    return "webm"


def resolve_media_path(rel_path: str) -> Path:
    base = settings.media_path.resolve()
    target = (base / rel_path).resolve()
    if not str(target).startswith(str(base)):
        raise ValueError("Invalid media path")
    return target


def save_audio_clip(entry_date: str, audio_bytes: bytes, mime_type: str = "audio/webm", duration_s: float = 0.0) -> dict:
    if len(audio_bytes) > MAX_AUDIO_BYTES:
        raise ValueError("Audiodatei ist zu groß (max. 50 MB).")

    parts = entry_date.split("-")
    year = parts[0] if len(parts) >= 2 else "2026"
    month = parts[1] if len(parts) >= 2 else "01"
    clip_id = uuid.uuid4().hex[:10]
    ext = _ext_from_audio_mime(mime_type)

    rel_dir = Path("audio") / year / month
    abs_dir = settings.media_path / rel_dir
    abs_dir.mkdir(parents=True, exist_ok=True)

    filename = f"{entry_date}_{clip_id}.{ext}"
    rel_path = (rel_dir / filename).as_posix()
    (settings.media_path / rel_path).write_bytes(audio_bytes)

    return {
        "id": clip_id,
        "path": rel_path,
        "mime": mime_type or f"audio/{ext}",
        "duration_s": round(float(duration_s or 0.0), 1),
    }


def probe_audio_duration(abs_path: Path) -> float:
    """Returns audio duration in seconds via ffprobe, or 0.0 if unavailable."""
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin or not abs_path.exists():
        return 0.0
    try:
        proc = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(abs_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            val = float(proc.stdout.strip())
            if val > 0:
                return round(val, 1)
    except Exception:
        pass
    return 0.0


def compress_audio_clip(
    rel_path: str,
    mime_type: str = "audio/webm",
    duration_s: float = 0.0,
    target_bitrate: str = DEFAULT_AUDIO_BITRATE,
    sample_rate: int = DEFAULT_AUDIO_SAMPLE_RATE,
) -> dict:
    """
    Transcodes a saved audio file to iOS/browser-compatible 24 kbps Mono AAC (.m4a)
    using ffmpeg (~0.54 MB per 3-minute recording, ~2 GB over 5 years at 6 min/day).
    Falls back cleanly to the original file if ffmpeg is unavailable or fails.
    """
    src_path = resolve_media_path(rel_path)
    if not src_path.exists() or not src_path.is_file():
        raise FileNotFoundError(f"Audiodatei nicht gefunden: {rel_path}")

    probed = duration_s if (duration_s and duration_s > 0) else probe_audio_duration(src_path)
    orig_size = src_path.stat().st_size

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        logger.info("ffmpeg not installed — keeping original audio file %s", rel_path)
        return {
            "path": rel_path,
            "mime": mime_type or "audio/webm",
            "duration_s": round(float(probed or 0.0), 1),
            "compressed": False,
            "size_bytes": orig_size,
        }

    base_dir = settings.media_path.resolve()
    tmp_out = src_path.with_name(f"{src_path.stem}_24k.tmp.m4a")
    final_out = src_path.with_suffix(".m4a")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(src_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-c:a",
        "aac",
        "-b:a",
        target_bitrate,
        "-movflags",
        "+faststart",
        str(tmp_out),
    ]

    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=120, check=False)
        if proc.returncode != 0 or not tmp_out.exists() or tmp_out.stat().st_size == 0:
            logger.warning(
                "ffmpeg compression failed for %s (rc=%s): %s",
                rel_path,
                proc.returncode,
                (proc.stderr or b"").decode("utf-8", errors="ignore")[:300],
            )
            if tmp_out.exists():
                tmp_out.unlink(missing_ok=True)
            return {
                "path": rel_path,
                "mime": mime_type or "audio/webm",
                "duration_s": round(float(probed or 0.0), 1),
                "compressed": False,
                "size_bytes": orig_size,
            }

        new_size = tmp_out.stat().st_size
        tmp_out.replace(final_out)
        if final_out != src_path and src_path.exists():
            src_path.unlink(missing_ok=True)

        final_rel = final_out.relative_to(base_dir).as_posix()
        final_dur = probed if (probed and probed > 0) else probe_audio_duration(final_out)
        logger.info(
            "Compressed audio %s -> %s (%d KB -> %d KB)",
            rel_path,
            final_rel,
            max(1, orig_size // 1024),
            max(1, new_size // 1024),
        )
        return {
            "path": final_rel,
            "mime": "audio/mp4",
            "duration_s": round(float(final_dur or 0.0), 1),
            "compressed": True,
            "size_bytes": new_size,
        }
    except Exception as exc:
        logger.warning("ffmpeg compression error for %s: %s", rel_path, exc)
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
        return {
            "path": rel_path,
            "mime": mime_type or "audio/webm",
            "duration_s": round(float(probed or 0.0), 1),
            "compressed": False,
            "size_bytes": orig_size,
        }


def save_win_photo(image_bytes: bytes, win_date: str) -> dict:
    if len(image_bytes) > MAX_PHOTO_BYTES:
        raise ValueError("Bild ist zu groß (max. 15 MB).")

    with Image.open(io.BytesIO(image_bytes)) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        elif img.mode == "L":
            img = img.convert("RGB")

        # Full image: max 2048px longest side, EXIF stripped by saving fresh JPEG
        full_img = img.copy()
        full_img.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
        width, height = full_img.size

        # Thumbnail: max 480px longest side
        thumb_img = img.copy()
        thumb_img.thumbnail((480, 480), Image.Resampling.LANCZOS)

    parts = win_date.split("-")
    year = parts[0] if len(parts) >= 2 else "2026"
    month = parts[1] if len(parts) >= 2 else "01"
    photo_uid = uuid.uuid4().hex[:12]

    rel_dir = Path("photos") / year / month
    abs_dir = settings.media_path / rel_dir
    abs_dir.mkdir(parents=True, exist_ok=True)

    file_rel = (rel_dir / f"{photo_uid}.jpg").as_posix()
    thumb_rel = (rel_dir / f"{photo_uid}_thumb.jpg").as_posix()

    full_img.save(settings.media_path / file_rel, format="JPEG", quality=85, optimize=True)
    thumb_img.save(settings.media_path / thumb_rel, format="JPEG", quality=80, optimize=True)

    return {
        "file_path": file_rel,
        "thumb_path": thumb_rel,
        "width": width,
        "height": height,
    }


def delete_media_file(rel_path: str) -> None:
    if not rel_path:
        return
    try:
        target = resolve_media_path(rel_path)
        if target.exists() and target.is_file():
            target.unlink()
    except Exception:
        pass
