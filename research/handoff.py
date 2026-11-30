"""Prepare an integrity-checked PDF and metadata sidecar for a private archive."""

import argparse
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

from .archive import download, validate_pdf
from .models import Paper, normalize_doi
from .sources import PublicHTTP, SourceError, public_reference


def prepare(index_path, doi, output, *, pdf=None, http=None):
    with index_path.open(encoding="utf-8") as stream:
        entry = json.load(stream)["papers"].get(f"doi:{doi}")
    if not entry or entry.get("download_status") not in {"downloaded", "duplicate_content"}:
        raise SourceError("DOI has no previously verified PDF in the index")
    digest = entry.get("sha256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", digest) or entry.get("doi") != doi:
        raise SourceError("Indexed PDF digest or DOI is invalid")
    paper = Paper(
        title=entry["title"], authors=entry["authors"], publication_date=entry["publication_date"],
        journal=entry["journal"], doi=doi, official_url=public_reference(entry["official_url"]),
        pdf_url=public_reference(entry["pdf_url"]), kind=entry["kind"],
    )
    if not paper.authors or not paper.title:
        raise SourceError("Indexed PDF lacks bibliographic identity")
    if pdf is None and http is None:
        raise SourceError("Provide a local PDF or explicitly request retrieval from the indexed source")

    with tempfile.TemporaryDirectory(prefix="research-handoff-") as temporary:
        staging = Path(temporary)
        if pdf is None:
            fetched_digest, _ = download(http, paper, staging)
            if fetched_digest != digest:
                raise SourceError("Publisher PDF differs from the indexed version")
            snapshot = staging / f"{digest}.pdf"
        else:
            snapshot = staging / "input.pdf"
            shutil.copyfile(pdf, snapshot)
        with snapshot.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        size = snapshot.stat().st_size
        if actual != digest or (entry.get("pdf_bytes") is not None and size != entry["pdf_bytes"]):
            raise SourceError("PDF SHA-256 or size differs from the index")
        validate_pdf(snapshot, paper)

        stem = re.sub(r"[^\w-]+", "-", paper.title).strip("-")[:80] or "paper"
        filename = f"{stem}-{digest[:12]}.pdf"
        manifest = {
            "title": paper.title, "authors": paper.authors, "doi": doi,
            "publication_date": paper.publication_date, "journal": paper.journal,
            "kind": paper.kind, "series": entry.get("series", ""),
            "original_url": paper.official_url, "source_pdf_url": paper.pdf_url,
            "filename": filename, "bytes": size, "sha256": digest,
        }
        output.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(snapshot, output / filename)
        (output / "archive-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--doi", type=normalize_doi, required=True)
    parser.add_argument("--output", type=Path, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--pdf", type=Path, help="Check an existing original or archived PDF")
    source.add_argument("--fetch", action="store_true", help="Fetch the exact version from the indexed URL")
    args = parser.parse_args(argv)
    if not args.doi:
        parser.error("a valid DOI is required")
    try:
        result = prepare(args.index, args.doi, args.output, pdf=args.pdf,
                         http=PublicHTTP() if args.fetch else None)
    except (SourceError, OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Handoff failed: {error if isinstance(error, SourceError) else type(error).__name__}\n")
    print(f"Verified {result['doi']} | {result['bytes']} bytes | SHA-256 {result['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
