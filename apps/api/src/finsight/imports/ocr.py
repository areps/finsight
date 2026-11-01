"""T2 local OCR with Tesseract (eng+msa when installed). Runs only in the worker, one page at a time, as a
subprocess with a memory cap, a single thread and a timeout, so it suits a 2-vCPU / 4-GB host (design §6).

Implementation choice: pages are rasterised with pdfium and read with Tesseract's word-level TSV output, so OCR
words carry coordinates and go through the same parsers as a text-layer PDF. This avoids OCRmyPDF's Ghostscript
dependency; the recognition engine is the same Tesseract."""

import csv
import io
import os
import shutil
import subprocess  # noqa: S404 - fixed argument list, no shell
import tempfile
import time
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from finsight.imports.files import MAX_IMAGE_PIXELS, MAX_PAGES
from finsight.imports.schema import Page, Word

DPI = 300
PAGE_TIMEOUT_S = 120
MEMORY_LIMIT = 1536 * 1024 * 1024


class OcrUnavailable(Exception):
    """Tesseract isn't installed on this server."""


class OcrCancelled(Exception):
    pass


class OcrFailed(Exception):
    """Transient: the OCR process crashed or timed out (retried by the job runner)."""


def tesseract() -> str:
    exe = shutil.which("tesseract")
    if not exe:
        raise OcrUnavailable("Tesseract is not installed on the Finsight server (needed for scanned documents).")
    return exe


@lru_cache
def languages() -> str:
    out = subprocess.run([tesseract(), "--list-langs"], capture_output=True, text=True, timeout=30, check=False)  # noqa: S603
    have = set(out.stdout.split())
    return "eng+msa" if "msa" in have else "eng"


def _limits():  # runs in the child before exec
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
    except ValueError, OSError, ImportError:  # not supported on every OS (e.g. macOS dev)
        pass


def _ocr_png(png: Path, cancelled: Callable[[], bool]) -> list[tuple[str, float, float, float, float]]:
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    proc = subprocess.Popen(  # noqa: S603
        [tesseract(), str(png), "stdout", "-l", languages(), "--psm", "6", "tsv"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        preexec_fn=_limits,  # noqa: PLW1509
    )
    started = time.monotonic()
    while proc.poll() is None:
        if cancelled():
            proc.kill()
            proc.wait()
            raise OcrCancelled()
        if time.monotonic() - started > PAGE_TIMEOUT_S:
            proc.kill()
            proc.wait()
            raise OcrFailed("OCR timed out")
        time.sleep(0.1)
    out, err = proc.communicate()
    if proc.returncode != 0:
        raise OcrFailed(f"tesseract exited {proc.returncode}: {err.decode(errors='replace')[:200]}")
    words = []
    for row in csv.DictReader(
        io.StringIO(out.decode("utf-8", errors="replace")), delimiter="\t", quoting=csv.QUOTE_NONE
    ):
        if row.get("level") != "5" or not (row.get("text") or "").strip():
            continue
        x, y, w, h = (float(row[k]) for k in ("left", "top", "width", "height"))
        words.append((row["text"].strip(), x, y, x + w, y + h))
    return words


def _to_page(n: int, words, px_w: int, px_h: int) -> Page:
    k = 72 / DPI  # pixels → PDF points, so parsers see the same geometry as a text-layer PDF
    return Page(n, px_w * k, px_h * k, [Word(t, x0 * k, t0 * k, x1 * k, b * k) for t, x0, t0, x1, b in words])


def ocr_pdf(data: bytes, cancelled: Callable[[], bool] = lambda: False) -> list[Page]:
    import pypdfium2 as pdfium

    tesseract()
    pdf = pdfium.PdfDocument(data)
    pages = []
    try:
        if len(pdf) > MAX_PAGES:
            raise OcrFailed("too many pages")
        with tempfile.TemporaryDirectory(prefix="finsight-ocr-") as tmp:
            os.chmod(tmp, 0o700)
            for i in range(len(pdf)):  # sequential: one page in memory at a time
                if cancelled():
                    raise OcrCancelled()
                img = pdf[i].render(scale=DPI / 72, grayscale=True).to_pil()
                png = Path(tmp) / f"p{i + 1}.png"
                img.save(png)
                pages.append(_to_page(i + 1, _ocr_png(png, cancelled), img.width, img.height))
                png.unlink()
                del img
    finally:
        pdf.close()
    return pages


def ocr_image(data: bytes, cancelled: Callable[[], bool] = lambda: False) -> list[Page]:
    from PIL import Image

    tesseract()
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS  # decompression-bomb guard
    img = Image.open(io.BytesIO(data))
    if img.width * img.height > MAX_IMAGE_PIXELS:
        raise OcrFailed("image too large")
    img = img.convert("L")
    with tempfile.TemporaryDirectory(prefix="finsight-ocr-") as tmp:
        os.chmod(tmp, 0o700)
        png = Path(tmp) / "img.png"
        img.save(png)
        return [_to_page(1, _ocr_png(png, cancelled), img.width, img.height)]
