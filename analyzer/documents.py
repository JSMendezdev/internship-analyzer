"""Read the text out of a saved résumé or posting (PDF, .txt or .md).

PDFs are read with pypdf, a small pure-Python library. Limits keep a wrong or hostile file
from tying the tool up: at most MAX_PDF_PAGES pages and MAX_TEXT_CHARS characters.
"""

import logging
import re
from pathlib import Path

# pypdf logs harmless repair notes ("Ignoring wrong pointing object ...") for PDFs saved by
# browsers. They are not errors and would only confuse the report, so only real errors show.
logging.getLogger("pypdf").setLevel(logging.ERROR)

TEXT_SUFFIXES = {".txt", ".md"}
DOCUMENT_SUFFIXES = TEXT_SUFFIXES | {".pdf"}
MAX_PDF_PAGES = 20
MAX_TEXT_CHARS = 100_000  # the same ceiling the analyzer uses for a posting (about 25,000 tokens)


class DocumentError(Exception):
    """A document whose text could not be read, worded for the user."""


def read_document_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        text = path.read_text(errors="replace")
    elif suffix == ".pdf":
        text = _pdf_text(path)
    else:
        raise DocumentError(f"{path.name}: can't read {suffix or 'this'} files; use PDF, .txt or .md")
    text = text.strip()
    if not text:
        raise DocumentError(f"{path.name}: no text found (a scanned image? save it as text-based PDF or .txt)")
    if len(text) > MAX_TEXT_CHARS:
        raise DocumentError(f"{path.name}: {len(text):,} characters of text; the limit is {MAX_TEXT_CHARS:,}")
    return text


def _pdf_text(path: Path) -> str:
    from pypdf import PdfReader  # imported here so the rest of the tool works without it

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise DocumentError(f"{path.name}: the PDF is password-protected")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise DocumentError(f"{path.name}: {len(reader.pages)} pages; the limit is {MAX_PDF_PAGES}")
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except DocumentError:
        raise
    except Exception as exc:  # pypdf raises many types for damaged files
        raise DocumentError(f"{path.name}: could not read this PDF ({type(exc).__name__})")


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_PHONE = re.compile(r"(\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}")


def remove_contact_details(text: str) -> str:
    """Blank out email addresses and phone numbers. Matching a résumé to a posting never
    needs them, so they are not sent to the API."""
    return _PHONE.sub("[phone]", _EMAIL.sub("[email]", text))
