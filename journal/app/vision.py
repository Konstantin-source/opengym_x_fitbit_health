import io
import json
import logging
from typing import Any, Optional

from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.config import settings
from app.llm import generate_structured, is_gemini_available

try:
    import pypdfium2 as pdfium
except ImportError:
    pdfium = None

try:
    from google.genai import types as genai_types
except ImportError:
    genai_types = None

logger = logging.getLogger(__name__)

MAX_VISION_FILE_BYTES = 30 * 1024 * 1024  # 30 MB
MAX_VISION_PAGES = 10
TARGET_PAGE_WIDTH = 2400
THUMB_WIDTH = 480


class VisionSmartSuggestion(BaseModel):
    title: str
    description: str = ""
    emoji: str = "🎯"
    category: str = "Persönlich"
    kind: str = "count"  # 'count' | 'hours'
    target_per_week: float = 3.0
    deadline: Optional[str] = None
    aliases: list[str] = Field(default_factory=list, max_length=6)


class VisionDetectedItem(BaseModel):
    page_no: int = 1
    title: str
    description: str = ""
    emoji: str = "🎯"
    category: str = "Persönlich"
    # Gemini native 2D box: [ymin, xmin, ymax, xmax] in 0..1000
    box_2d: list[int] = Field(default_factory=lambda: [100, 100, 350, 350], min_length=4, max_length=4)
    group_key: str = ""
    match_goal_id: Optional[str] = None
    match_reason: str = ""
    suggestion: Optional[VisionSmartSuggestion] = None


class VisionGoalGroup(BaseModel):
    group_key: str
    area: str = Field(..., description="Übergeordneter Lebensbereich z. B. 'Karriere & Finanzen', 'Sport & Gesundheit', 'Soziales Umfeld', 'Selbsterfüllung'")
    title: str = Field(..., description="Ein einziges klares, gebündeltes Ziel für diese Gruppe")
    description: str = ""
    emoji: str = "🎯"
    category: str = "Persönlich"
    kind: str = "count"  # 'count' | 'hours'
    target_per_week: float = 3.0
    deadline: Optional[str] = None
    aliases: list[str] = Field(default_factory=list, max_length=6)
    match_goal_id: Optional[str] = None
    match_reason: str = ""


class VisionAnalysisResult(BaseModel):
    summary: str = ""
    themes: list[str] = Field(default_factory=list)
    groups: list[VisionGoalGroup] = Field(default_factory=list)
    items: list[VisionDetectedItem] = Field(default_factory=list)


def _is_pdf_bytes(raw: bytes) -> bool:
    return bool(raw) and raw.lstrip().startswith(b"%PDF")


def inspect_vision_bytes(file_bytes: bytes, filename: str = "") -> dict[str, Any]:
    if not file_bytes:
        raise ValueError("Leere Datei.")
    if len(file_bytes) > MAX_VISION_FILE_BYTES:
        raise ValueError("Datei darf maximal 30 MB groß sein.")

    if _is_pdf_bytes(file_bytes):
        if pdfium is None:
            raise ValueError("PDF-Unterstützung (pypdfium2) ist nicht installiert. Bitte PNG/JPG/WebP hochladen.")
        doc = pdfium.PdfDocument(file_bytes)
        try:
            page_count = len(doc)
            if page_count < 1:
                raise ValueError("PDF enthält keine Seiten.")
            if page_count > MAX_VISION_PAGES:
                raise ValueError(f"PDF hat {page_count} Seiten (maximal {MAX_VISION_PAGES} erlaubt).")

            pages_meta = []
            landscape_count = 0
            for idx in range(page_count):
                page = doc[idx]
                w, h = page.get_size()
                ratio = (w / h) if h > 0 else 1.0
                is_land = ratio >= 1.15
                if is_land:
                    landscape_count += 1
                pages_meta.append({
                    "page_no": idx + 1,
                    "width": round(w, 1),
                    "height": round(h, 1),
                    "ratio": round(ratio, 2),
                    "is_landscape": is_land,
                })

            return {
                "file_type": "pdf",
                "page_count": page_count,
                "is_landscape": landscape_count == page_count,
                "pages": pages_meta,
            }
        finally:
            doc.close()

    # Otherwise try Pillow image (PNG, JPG, WebP, HEIC, etc.)
    try:
        with Image.open(io.BytesIO(file_bytes)) as im:
            im = ImageOps.exif_transpose(im)
            w, h = im.size
    except Exception:
        raise ValueError("Ungültiges Dateiformat. Unterstützt werden PDF, PNG, JPG und WebP.")

    ratio = (w / h) if h > 0 else 1.0
    is_land = ratio >= 1.15
    return {
        "file_type": "image",
        "page_count": 1,
        "is_landscape": is_land,
        "pages": [{
            "page_no": 1,
            "width": w,
            "height": h,
            "ratio": round(ratio, 2),
            "is_landscape": is_land,
        }],
    }


def _save_rendered_page(pil_img: Image.Image, rel_dir: str, page_no: int, rotate: int = 0) -> dict[str, Any]:
    pil_img = pil_img.convert("RGB")
    if rotate == 90:
        pil_img = pil_img.rotate(-90, expand=True)

    w_px, h_px = pil_img.size
    if w_px > TARGET_PAGE_WIDTH:
        new_h = max(1, int(round(h_px * (TARGET_PAGE_WIDTH / w_px))))
        pil_img = pil_img.resize((TARGET_PAGE_WIDTH, new_h), Image.Resampling.LANCZOS)
        w_px, h_px = pil_img.size

    img_rel = f"{rel_dir}/page_{page_no}.webp"
    thumb_rel = f"{rel_dir}/thumb_{page_no}.webp"
    pil_img.save(settings.media_path / img_rel, format="WEBP", quality=86, method=4)

    thumb_img = pil_img.copy()
    thumb_img.thumbnail((THUMB_WIDTH, THUMB_WIDTH), Image.Resampling.LANCZOS)
    thumb_img.save(settings.media_path / thumb_rel, format="WEBP", quality=80, method=4)

    return {
        "page_no": page_no,
        "image_path": img_rel,
        "thumb_path": thumb_rel,
        "width": w_px,
        "height": h_px,
    }


def render_vision_file(
    file_bytes: bytes,
    year: int,
    version: int,
    rotate: int = 0,
    filename: str = "",
) -> dict[str, Any]:
    info = inspect_vision_bytes(file_bytes, filename=filename)
    rel_dir = f"vision/{year}/v{version}"
    abs_dir = settings.media_path / rel_dir
    abs_dir.mkdir(parents=True, exist_ok=True)

    rendered_pages: list[dict[str, Any]] = []

    if info["file_type"] == "pdf":
        source_rel = f"{rel_dir}/board.pdf"
        (settings.media_path / source_rel).write_bytes(file_bytes)
        doc = pdfium.PdfDocument(file_bytes)
        try:
            for idx in range(len(doc)):
                page = doc[idx]
                pw, ph = page.get_size()
                target_dim = max(pw, ph)
                scale = max(1.0, min(4.0, TARGET_PAGE_WIDTH / max(1.0, target_dim)))
                bitmap = page.render(scale=scale)
                pil_img = bitmap.to_pil()
                rendered_pages.append(_save_rendered_page(pil_img, rel_dir, idx + 1, rotate=rotate))
        finally:
            doc.close()
    else:
        ext = "png" if filename.lower().endswith(".png") else "webp" if filename.lower().endswith(".webp") else "jpg"
        source_rel = f"{rel_dir}/source.{ext}"
        (settings.media_path / source_rel).write_bytes(file_bytes)
        with Image.open(io.BytesIO(file_bytes)) as im:
            im = ImageOps.exif_transpose(im)
            rendered_pages.append(_save_rendered_page(im, rel_dir, 1, rotate=rotate))

    return {
        "source_path": source_rel,
        "file_type": info["file_type"],
        "page_count": info["page_count"],
        "pages": rendered_pages,
    }


def normalize_bbox(raw_box: dict[str, Any]) -> dict[str, float]:
    x = max(0.0, min(0.95, float(raw_box.get("x", 0.1))))
    y = max(0.0, min(0.95, float(raw_box.get("y", 0.1))))
    w = max(0.04, min(1.0 - x, float(raw_box.get("w", 0.2))))
    h = max(0.04, min(1.0 - y, float(raw_box.get("h", 0.2))))
    return {"x": round(x, 4), "y": round(y, 4), "w": round(w, 4), "h": round(h, 4)}


def rotate_bbox_90_cw(bbox: dict[str, Any]) -> dict[str, float]:
    x = float(bbox.get("x", 0.1))
    y = float(bbox.get("y", 0.1))
    w = float(bbox.get("w", 0.2))
    h = float(bbox.get("h", 0.2))
    return normalize_bbox({"x": 1.0 - (y + h), "y": x, "w": h, "h": w})


def box2d_to_bbox(box_2d: list[int]) -> dict[str, float]:
    if not box_2d or len(box_2d) != 4:
        return {"x": 0.1, "y": 0.1, "w": 0.25, "h": 0.25}
    ymin, xmin, ymax, xmax = [max(0, min(1000, int(v))) for v in box_2d]
    if ymax <= ymin:
        ymax = min(1000, ymin + 100)
    if xmax <= xmin:
        xmax = min(1000, xmin + 100)
    return normalize_bbox({
        "x": xmin / 1000.0,
        "y": ymin / 1000.0,
        "w": (xmax - xmin) / 1000.0,
        "h": (ymax - ymin) / 1000.0,
    })


def crop_vision_item(image_rel_path: str, bbox: dict[str, Any], out_rel_path: str) -> str:
    src = settings.media_path / image_rel_path
    if not src.exists():
        return ""
    nb = normalize_bbox(bbox)
    with Image.open(src) as im:
        w, h = im.size
        left = max(0, int(round(nb["x"] * w)))
        top = max(0, int(round(nb["y"] * h)))
        right = min(w, max(left + 16, int(round((nb["x"] + nb["w"]) * w))))
        bottom = min(h, max(top + 16, int(round((nb["y"] + nb["h"]) * h))))
        cropped = im.crop((left, top, right, bottom)).convert("RGB")
        cropped.thumbnail((800, 800), Image.Resampling.LANCZOS)
        dest = settings.media_path / out_rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        cropped.save(dest, format="WEBP", quality=84, method=4)
    return out_rel_path


def analyze_vision_board(
    year: int,
    pages: list[dict[str, Any]],
    active_goals: list[dict[str, Any]],
    session: Session,
) -> VisionAnalysisResult:
    if not is_gemini_available() or genai_types is None:
        raise RuntimeError("Gemini API ist nicht konfiguriert.")

    goals_summary = [
        {
            "goal_id": g["goal_id"],
            "title": g["title"],
            "category": g.get("category", "Persönlich"),
            "kind": g.get("kind", "count"),
        }
        for g in active_goals
    ]

    prompt_text = (
        f"Du analysierst ein persönliches Visionboard für das Jahr {year} ({len(pages)} Seite(n)).\n"
        "WICHTIG – ZWEI SCHRITTE:\n"
        "1. `items`: Erkenne alle einzelnen visuellen/textlichen Elemente (Bilder, Zitate, Collagen-Blöcke) auf den Seiten mit `page_no` (1-basiert), "
        "`box_2d` ([ymin, xmin, ymax, xmax] in 0..1000), kurzem `title`, `emoji`, `category` und weise jedes Element über `group_key` einer Gruppe zu.\n"
        "2. `groups`: BÜNDELE thematisch zusammengehörige Elemente zu 4 bis 7 sinnvollen, klar formulierten Lebensbereich-Zielen "
        "(z. B. `Karriere & Finanzen`, `Sport & Gesundheit`, `Soziales Umfeld`, `Selbsterfüllung & Reisen`, `Bildung & Projekte`).\n"
        "   - Lege NIEMALS für jedes einzelne Bild ein separates Ziel an! Wenn z. B. 5 Sport-Bilder auf dem Board sind, "
        "gib alle 5 als `items` mit demselben `group_key: 'sport'` zurück, aber erstelle dafür NUR EINE Gruppe in `groups`!\n"
        "   - Vergleiche JEDE Gruppe mit den bestehenden aktiven Zielen des Nutzers! "
        "Wenn ein bestehendes Ziel schon passt, setze `match_goal_id` exakt auf dessen `goal_id` und erkläre in `match_reason` kurz warum.\n"
        "   - Gib pro Gruppe `kind` ('hours' oder 'count'), `target_per_week` und 4-6 deutsche `aliases` (Kleinbuchstaben) an.\n"
        "   - `themes`: 3-6 kurze Themen des Visionboards.\n\n"
        f"Bestehende aktive Ziele:\n{json.dumps(goals_summary, ensure_ascii=False)}"
    )

    contents: list[Any] = [prompt_text]
    for p in pages:
        img_path = settings.media_path / p["image_path"]
        if img_path.exists():
            contents.append(f"Seite {p['page_no']}:")
            contents.append(
                genai_types.Part.from_bytes(
                    data=img_path.read_bytes(),
                    mime_type="image/webp",
                )
            )

    return generate_structured(
        prompt=contents,
        schema_cls=VisionAnalysisResult,
        purpose="vision_analysis",
        session=session,
        temperature=0.25,
    )
