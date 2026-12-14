"""Local Thai and English OCR for scanned PDF pages."""

from hashlib import sha256
from math import isfinite
from pathlib import Path
from threading import Lock
from urllib.request import urlopen
from uuid import uuid4


TESSDATA = Path(__file__).resolve().parent / ".kb-cache" / "tessdata"
MODEL_URL = (
    "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/"
    "87416418657359cb625c412a48b6e1d6d41c29bd/"
)
CHECKSUMS = {
    "tha": "294227cc2d1292b0acb28d61d4115c88252b96d466ca90b417cf4cf0c67bf07c",
    "eng": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
}
# PyMuPDF cannot safely process concurrent requests in multiple threads.
PDF_LOCK = Lock()


def ensure_models():
    """Fetch the pinned language files once. No user data leaves the computer."""
    try:
        TESSDATA.mkdir(exist_ok=True, parents=True)
        for language, expected in CHECKSUMS.items():
            target = TESSDATA / f"{language}.traineddata"
            if target.is_file() and sha256(target.read_bytes()).hexdigest() == expected:
                continue
            with urlopen(MODEL_URL + target.name, timeout=30) as response:
                data = response.read(6 * 1024 * 1024)
            if sha256(data).hexdigest() != expected:
                raise RuntimeError("OCR language file failed verification. Run python ocr.py to retry.")
            temporary = target.with_suffix(f".{uuid4().hex}.tmp")
            try:
                temporary.write_bytes(data)
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
    except OSError as exc:
        raise RuntimeError(
            "Could not prepare Thai and English OCR. Check the connection and run python ocr.py."
        ) from exc


def recognize(page):
    # Cap the longest raster edge even for very large paper sizes.
    longest = max(page.rect.width, page.rect.height)
    if not isfinite(longest) or not 0 < longest <= 72 * 3200:
        raise RuntimeError("Unsupported page dimensions for OCR. Resize the PDF and retry.")
    dpi = min(220, int(72 * 3200 / longest))
    try:
        textpage = page.get_textpage_ocr(
            language="tha+eng", full=True, dpi=dpi, tessdata=str(TESSDATA)
        )
        return textpage.extractText().strip()
    except Exception as exc:
        raise RuntimeError(
            f"OCR failed on page {page.number + 1}. Check the PDF and run python ocr.py."
        ) from exc


def read_pages(data, reader):
    """Keep the native text layer unless the page needs recognition."""
    import pymupdf

    models_ready = False
    with PDF_LOCK, pymupdf.open(stream=data, filetype="pdf") as document:
        for number, native_page in enumerate(reader.pages, 1):
            try:
                text = (native_page.extract_text() or "").replace("\x00", "").strip()
            except Exception:
                # A broken text layer can still be rendered by MuPDF.
                text = ""
            label = f"Page {number}"
            if len(text) >= 80 and text.count("\ufffd") * 5 < len(text):
                yield label, text, False
                continue
            page = document[number - 1]
            # Scans sometimes have a selectable page number or short footer.
            marks = page.get_bboxlog()
            large_image = any(
                kind == "fill-image"
                and (pymupdf.Rect(box) & page.rect).get_area() >= page.rect.get_area() * 0.35
                for kind, box in marks
            )
            readable = any(ch.isalnum() for ch in text) and text.count("\ufffd") * 5 < len(text)
            if not marks or (readable and not large_image):
                yield label, text, False
                continue
            if not models_ready:
                ensure_models()
                models_ready = True
            result = recognize(page)
            if any(ch.isalnum() for ch in result):
                yield label, result, True
            else:
                yield label, text if readable else "", False


if __name__ == "__main__":
    ensure_models()
    print("Thai and English OCR language files are ready.")
