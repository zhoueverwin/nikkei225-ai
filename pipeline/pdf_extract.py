"""
PDF text extraction using PyMuPDF.

Extracts raw text from 決算短信 PDFs for downstream regex parsing.
"""

import base64
from pathlib import Path

import fitz  # PyMuPDF


def extract_text(pdf_path: str | Path, pages: list[int] = None) -> list[str]:
    """Extract text from specified pages (0-indexed). Default: all pages."""
    doc = fitz.open(str(pdf_path))
    if pages is None:
        pages = list(range(len(doc)))
    result = []
    for p in pages:
        if p < len(doc):
            result.append(doc[p].get_text())
    doc.close()
    return result


def extract_full_text(pdf_path: str | Path, max_pages: int = 10) -> str:
    """Extract text from first N pages, concatenated."""
    pages = extract_text(pdf_path, list(range(max_pages)))
    return "\n\n--- PAGE BREAK ---\n\n".join(pages)


def render_page_to_base64(pdf_path: str | Path, page_num: int = 0,
                          dpi: int = 200) -> str:
    """Render a PDF page as PNG, return base64 string for Claude Vision."""
    doc = fitz.open(str(pdf_path))
    page = doc[page_num]
    mat = fitz.Matrix(dpi / 72, dpi / 72)
    pix = page.get_pixmap(matrix=mat)
    png_bytes = pix.tobytes("png")
    doc.close()
    return base64.b64encode(png_bytes).decode("ascii")


def get_page_count(pdf_path: str | Path) -> int:
    doc = fitz.open(str(pdf_path))
    count = len(doc)
    doc.close()
    return count
