import os
import re
import subprocess
import warnings
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageChops, ImageFilter, ImageOps, UnidentifiedImageError

from invoice import SkillError

MAX_FILE = 25_000_000
MAX_PAGES = 30
MAX_TEXT = 30_000
MAX_IMAGE_PIXELS = 25_000_000
MAX_OCR_DIMENSION = 2500


def run_tool(name, *arguments):
    try:
        return subprocess.run(
            [name, *map(str, arguments)], check=True, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=45,
            env={**os.environ, "LC_ALL": "C"},
        ).stdout
    except FileNotFoundError as exc:
        raise SkillError(f"Missing executable: {name}.") from exc
    except subprocess.TimeoutExpired as exc:
        raise SkillError(f"{name} timed out.") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise SkillError(f"{name} failed to process the document.") from exc


def extract_text(path, language="spa+eng"):
    path = Path(path).resolve()
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_FILE:
        raise SkillError("Input must be a nonempty file of at most 25 MB.")
    suffix = path.suffix.lower()
    if suffix in (".jpg", ".jpeg", ".png"):
        with TemporaryDirectory(prefix="invoice-ocr-") as directory:
            text = ocr_image(path, language, Path(directory))
    elif suffix == ".pdf":
        text = extract_pdf(path, language)
    else:
        raise SkillError("Supported input formats: PDF, JPEG and PNG.")
    if not text or len(text) > MAX_TEXT:
        raise SkillError("Document text is empty or exceeds 30,000 characters.")
    return text


def ocr_image(path, language, directory):
    normalized = directory / "normalized.png"
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path, formats=("PNG", "JPEG")) as source:
                if source.width * source.height > MAX_IMAGE_PIXELS:
                    raise SkillError("Image exceeds the 25 megapixel OCR limit.")
                gray = ImageOps.exif_transpose(source).convert("L")
                gray.thumbnail((MAX_OCR_DIMENSION, MAX_OCR_DIMENSION))
        background = gray.filter(ImageFilter.GaussianBlur(radius=25))
        contrast = ImageChops.subtract(background, gray)
        contrast.point(lambda pixel: 0 if pixel >= 20 else 255).save(normalized)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise SkillError("Image exceeds the 25 megapixel OCR limit.") from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise SkillError("Could not preprocess the image for OCR.") from exc
    return run_tool("tesseract", normalized, "stdout", "-l", language, "--psm", "3",
                    "-c", "preserve_interword_spaces=1").strip()


def extract_pdf(path, language):
    info = run_tool("pdfinfo", path)
    pages = re.search(r"^Pages:\s+(\d+)", info, re.MULTILINE)
    if not pages or not 1 <= int(pages[1]) <= MAX_PAGES:
        raise SkillError("PDF must contain between 1 and 30 pages.")
    texts = []
    with TemporaryDirectory(prefix="invoice-ocr-") as directory:
        for page in range(1, int(pages[1]) + 1):
            selection = ("-f", page, "-l", page)
            text = run_tool("pdftotext", *selection, "-layout", "-enc", "UTF-8", path, "-").strip()
            if sum(char.isalnum() for char in text) < 20:
                image = Path(directory) / "page"
                run_tool("pdftoppm", *selection, "-scale-to", "2500", "-singlefile", "-png", path, image)
                text = ocr_image(image.with_suffix(".png"), language, Path(directory))
                image.with_suffix(".png").unlink()
            texts.append(text)
    return "\n\n".join(texts).strip()
