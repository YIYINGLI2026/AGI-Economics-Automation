"""Small on-disk archive with an atomic, versionable JSON index."""

import hashlib
import json
import os
import tempfile
from http.client import HTTPException
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from .models import Paper, canonical
from .notebooklm import PENDING_INTEGRATION
from .sources import NetworkError, SourceError, publisher_hosts

MAX_PDF_BYTES = 40 * 1024 * 1024


class PdfError(SourceError):
    pass


def paper_key(paper: Paper) -> str:
    if paper.doi:
        return f"doi:{paper.doi}"
    if paper.publisher_id:
        return paper.publisher_id
    return f"title:{title_key(paper.title, paper.authors, paper.publication_date)}"


def title_key(title, authors, published):
    names = "|".join(canonical(author) for author in authors)
    return f"{canonical(title)}|{names}|{published[:4]}"


def matching_research(entry, paper):
    return title_key(entry["title"], entry["authors"], entry["publication_date"]) == (
        title_key(paper.title, paper.authors, paper.publication_date)
    )


class Index:
    def __init__(self, path: Path):
        self.path = path
        self.entries = json.loads(path.read_text(encoding="utf-8"))["papers"] if path.exists() else {}

    def duplicate(self, paper, *, include_pending=False):
        key = paper_key(paper)
        for existing_key, entry in self.entries.items():
            admitted = entry.get("academic_screening_status") == "Accepted"
            if entry["download_status"] not in {"downloaded", "duplicate_content"} and not (
                include_pending and admitted
            ):
                continue
            same_version = entry["kind"] == paper.kind and matching_research(entry, paper)
            if key == existing_key or same_version:
                return existing_key
            related = bool(paper.doi and paper.doi in entry["related_dois"]) or (
                bool(entry["doi"]) and entry["doi"] in paper.related_dois
            )
            if related and (paper.kind == entry["kind"] or entry["kind"] == "journal_article"):
                return existing_key
        return None

    def hash_owner(self, digest):
        return next((key for key, entry in self.entries.items()
                     if entry.get("sha256") == digest and entry["download_status"] == "downloaded"), None)

    def record(self, paper, date, status, **fields):
        key = paper_key(paper)
        previous = self.entries.get(key, {})
        record = paper.index_entry(date)
        if record["citations"] is None and previous.get("citations") is not None:
            record["citations"] = previous["citations"]
        record.update(download_status=status, **fields)
        record["academic_screening_status"] = "Accepted" if (
            fields.get("selection_reason") or previous.get("academic_screening_status") == "Accepted"
        ) else "Not Screened"
        record["metadata_verification_status"] = "Verified"
        record["pdf_download_status"] = {
            "downloaded": "Downloaded",
            "duplicate_content": "Downloaded (Duplicate Content)",
        }.get(status, "Pending Download")
        if previous.get("selection_reason"):
            record.setdefault("selection_reason", previous["selection_reason"])
        record["notebooklm_import_status"] = previous.get("notebooklm_import_status", PENDING_INTEGRATION)
        record["related_records"] = sorted(
            existing_key for existing_key, existing in self.entries.items()
            if existing_key != key and (
                (existing["doi"] and existing["doi"] in paper.related_dois)
                or (paper.doi and paper.doi in existing["related_dois"])
                or (existing["kind"] != paper.kind and matching_research(existing, paper))
            )
        )
        self.entries[key] = record
        self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.path.parent, delete=False
        ) as temporary:
            try:
                json.dump({"schema_version": 1, "papers": self.entries}, temporary,
                          ensure_ascii=False, indent=2, sort_keys=True)
                temporary.write("\n")
                temporary.flush()
                os.replace(temporary.name, self.path)
            finally:
                Path(temporary.name).unlink(missing_ok=True)


def validate_pdf(path, paper):
    with path.open("rb") as stream:
        if not stream.read(5) == b"%PDF-":
            raise PdfError("Response is not a PDF")
        stream.seek(-min(path.stat().st_size, 2048), os.SEEK_END)
        if not stream.read().rstrip().endswith(b"%%EOF"):
            raise PdfError("PDF end marker missing")
    try:
        with path.open("rb") as stream:
            document = PdfReader(stream, strict=True)
            if document.is_encrypted or not len(document.pages):
                raise PdfError("PDF is encrypted or has no pages")
            text = canonical(" ".join(page.extract_text() for page in document.pages[:2]))
    except (PyPdfError, ValueError, OSError):
        raise PdfError("PDF parser could not verify the document") from None
    if canonical(paper.title) not in text:
        raise PdfError("PDF title does not match official metadata")
    name = paper.authors[0]
    if "," in name:
        name = name.split(",", 1)[0]
    first = canonical(name).split()
    if not first or first[-1] not in text.split():
        raise PdfError("PDF first author does not match official metadata")


def download(http, paper, directory):
    directory.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    count = 0
    with tempfile.NamedTemporaryFile(dir=directory, suffix=".part", delete=False) as temporary:
        path = Path(temporary.name)
        try:
            with http.open(paper.pdf_url) as response:
                source = paper.pdf_url if paper.pdf_url in paper.pdf_options else paper.official_url
                if urlsplit(response.geturl()).hostname not in publisher_hosts(source):
                    raise NetworkError("PDF redirected away from the verified publisher")
                length = response.headers.get("Content-Length", "")
                size = int(length) if length.isdecimal() else None
                if size is not None and size > MAX_PDF_BYTES:
                    raise PdfError("PDF exceeds download size limit")
                while chunk := response.read(65536):
                    count += len(chunk)
                    if count > MAX_PDF_BYTES:
                        raise PdfError("PDF exceeds download size limit")
                    digest.update(chunk)
                    temporary.write(chunk)
                if size is not None and count != size:
                    raise PdfError("PDF response length mismatch")
            temporary.flush()
            validate_pdf(path, paper)
            checksum = digest.hexdigest()
            destination = directory / f"{checksum}.pdf"
            os.replace(path, destination)
            return checksum, count
        except (URLError, OSError, HTTPException):
            raise NetworkError("PDF transfer did not complete") from None
        finally:
            path.unlink(missing_ok=True)
