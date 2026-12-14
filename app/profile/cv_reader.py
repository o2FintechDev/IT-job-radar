"""Lecture du fichier CV (PDF, Word, texte)."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from pathlib import PurePath

MAX_CV_BYTES = 5 * 1024 * 1024
SUPPORTED = {".pdf": "application/pdf", ".docx": "docx", ".txt": "text/plain", ".md": "text/plain"}


class CvReadError(ValueError):
    """CV illisible : le message est destiné à l'utilisateur."""


@dataclass(frozen=True)
class CvFile:
    filename: str
    extension: str
    content: bytes
    text: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()

    @property
    def is_pdf(self) -> bool:
        return self.extension == ".pdf"


def _pdf_text(content: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(content))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except (PdfReadError, ValueError) as exc:
        raise CvReadError("Le PDF est illisible ou protégé par mot de passe.") from exc


def _docx_text(content: bytes) -> str:
    from docx import Document

    try:
        document = Document(io.BytesIO(content))
    except Exception as exc:  # python-docx lève des erreurs variées sur un fichier abîmé
        raise CvReadError("Le fichier Word est illisible.") from exc
    lines = [paragraph.text for paragraph in document.paragraphs]
    # Beaucoup de CV Word sont mis en page dans des tableaux.
    for table in document.tables:
        for row in table.rows:
            lines.extend(cell.text for cell in row.cells)
    return "\n".join(lines)


def read_cv(filename: str, content: bytes) -> CvFile:
    extension = PurePath(filename or "").suffix.lower()
    if extension not in SUPPORTED:
        raise CvReadError("Format non pris en charge : envoie ton CV en PDF, Word (.docx) ou .txt.")
    if not content:
        raise CvReadError("Le fichier est vide.")
    if len(content) > MAX_CV_BYTES:
        raise CvReadError("Le fichier dépasse 5 Mo.")

    if extension == ".pdf":
        text = _pdf_text(content)
    elif extension == ".docx":
        text = _docx_text(content)
    else:
        text = content.decode("utf-8", errors="replace")

    text = "\n".join(line.rstrip() for line in text.splitlines() if line.strip())
    if not text and extension != ".pdf":
        raise CvReadError("Aucun texte trouvé dans le fichier.")
    # Un PDF scanné n'a pas de texte : Claude sait le lire, le mode hors ligne non.
    return CvFile(filename=PurePath(filename).name, extension=extension, content=content, text=text)
