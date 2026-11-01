"""PDF handling on the Finsight application server (C1): decrypt, read the text layer with coordinates, render
pages to PNG for the review screen. Nothing here runs in the browser, and nothing is sent anywhere."""

import io

import pikepdf

from finsight.core.errors import Unprocessable
from finsight.imports.files import MAX_PAGES
from finsight.imports.schema import Page, Word

TEXT_LAYER_MIN_CHARS = 40  # per page, on average: below this the PDF is treated as a scan (T2)


def is_encrypted(data: bytes) -> bool:
    try:
        with pikepdf.open(io.BytesIO(data)) as pdf:
            return pdf.is_encrypted  # owner-password-only PDFs open without a password
    except pikepdf.PasswordError:
        return True
    except pikepdf.PdfError as e:
        raise Unprocessable("pdf_unreadable", "This PDF can't be opened. It may be damaged.") from e


def decrypt(data: bytes, password: str | None) -> tuple[bytes, int]:
    """→ (decrypted bytes, page count). Raises 422 on a wrong/missing password or too many pages."""
    try:
        with pikepdf.open(io.BytesIO(data), password=password or "") as pdf:
            n = len(pdf.pages)
            if n > MAX_PAGES:
                raise Unprocessable("pdf_too_many_pages", f"PDFs up to {MAX_PAGES} pages are accepted.")
            out = io.BytesIO()
            pdf.save(out, encryption=False)
            return out.getvalue(), n
    except pikepdf.PasswordError as e:
        if password:
            raise Unprocessable("pdf_password_wrong", "That password doesn't open this PDF.") from e
        raise Unprocessable("pdf_password_required", "This PDF is password-protected. Enter its password.") from e
    except pikepdf.PdfError as e:
        raise Unprocessable("pdf_unreadable", "This PDF can't be opened. It may be damaged.") from e


def text_pages(data: bytes) -> list[Page]:
    import pdfplumber

    pages = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for i, p in enumerate(pdf.pages, 1):
            words = [
                Word(w["text"], float(w["x0"]), float(w["top"]), float(w["x1"]), float(w["bottom"]))
                for w in p.extract_words(keep_blank_chars=False, use_text_flow=False, x_tolerance=1.5)
            ]
            pages.append(Page(i, float(p.width), float(p.height), words))
    return pages


def has_text_layer(pages: list[Page]) -> bool:
    if not pages:
        return False
    chars = sum(len(w.text) for p in pages for w in p.words)
    return chars / len(pages) >= TEXT_LAYER_MIN_CHARS


def render_png(data: bytes, page_no: int, scale: float = 1.5) -> bytes:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    try:
        if not 1 <= page_no <= len(pdf):
            raise Unprocessable("page_not_found", "That page doesn't exist.")
        img = pdf[page_no - 1].render(scale=scale).to_pil()
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()
    finally:
        pdf.close()


def page_size(data: bytes, page_no: int) -> tuple[float, float]:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    try:
        return pdf[page_no - 1].get_size()
    finally:
        pdf.close()
