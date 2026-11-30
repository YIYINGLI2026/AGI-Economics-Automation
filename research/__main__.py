"""Run a bounded scholarly search or verify one known DOI."""

import argparse
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .archive import Index, download, paper_key
from .models import RECENT_WINDOWS, discovery_start, normalize_doi, topics_for
from .sources import (
    Candidate, NetworkError, PublicHTTP, SERIES_LISTS, SourceError,
    crossref_search, openalex_search, publisher_list, verify,
)

LOGGER = logging.getLogger("research")
QUERY_TERMS = (
    "economics agentic AI artificial intelligence",
    "AI production function general equilibrium",
    "AI labour displacement complementarity",
    "AI wages employment working hours",
    "AI income wealth distribution",
    "AI capital ownership",
    "AI economic growth productivity",
    "AI taxation redistribution basic income",
    "AI economic institutions",
    "AI leisure tourism demand",
)


def acquire(http, index, directory, paper, today):
    key = paper_key(paper)
    if existing := index.duplicate(paper):
        LOGGER.info("Duplicate %s matches %s", key, existing)
        return "duplicate"
    if not paper.pdf_url:
        index.record(paper, today, "not_available")
        LOGGER.info("No approved PDF URL for %s", key)
        return "not_available"
    try:
        digest, size = download(http, paper, directory)
    except SourceError as error:
        index.record(paper, today, "download_failed")
        LOGGER.warning("Download failed for %s: %s", key, error)
        return "download_failed"
    if existing := index.hash_owner(digest):
        index.record(paper, today, "duplicate_content", sha256=digest, duplicate_of=existing)
        LOGGER.info("Identical PDF %s already indexed by %s", key, existing)
        return "duplicate"
    index.record(paper, today, "downloaded", sha256=digest, pdf_bytes=size)
    LOGGER.info("Downloaded %s | %s | %d bytes | SHA-256 %s", key, paper.title, size, digest)
    return "downloaded"


def discover(http, index, directory, today, limit, api_key):
    disabled = set()
    examined = set()
    completed_queries = 0
    downloaded = 0
    duplicate_count = 0
    windows = (today - RECENT_WINDOWS[0], today - RECENT_WINDOWS[1], discovery_start(today))
    for tier, start in enumerate(windows):
        candidates = {}
        for query in QUERY_TERMS:
            providers = {
                "Crossref": lambda: crossref_search(http, query, start, today, formal_only=tier == 0),
                "OpenAlex": lambda: openalex_search(http, query, start, today, api_key, important=tier == 2),
            }
            for name, search in providers.items():
                if name in disabled:
                    continue
                try:
                    batch = search()
                except (SourceError, KeyError, TypeError) as error:
                    LOGGER.warning("%s discovery unavailable: %s", name, error)
                    disabled.add(name)
                    continue
                completed_queries += 1
                for candidate in batch:
                    key = candidate.doi or candidate.url
                    previous = candidates.get(key)
                    if previous is None or (candidate.citations, bool(candidate.url)) > (
                        previous.citations, bool(previous.url)
                    ):
                        candidates[key] = candidate
        if tier == 1:
            if "Crossref" not in disabled:
                try:
                    batch = crossref_search(http, "artificial intelligence economics", start, today,
                                            prefix="10.3386")
                except (SourceError, KeyError, TypeError) as error:
                    LOGGER.warning("NBER DOI discovery unavailable: %s", error)
                else:
                    completed_queries += 1
                    for candidate in batch:
                        candidates.setdefault(candidate.doi, candidate)
            for url in SERIES_LISTS:
                try:
                    batch = publisher_list(http, url)
                except (SourceError, ValueError) as error:
                    LOGGER.warning("%s discovery unavailable: %s", urlsplit(url).hostname, error)
                    continue
                completed_queries += 1
                for candidate in batch:
                    candidates.setdefault(candidate.url, candidate)
        LOGGER.info("Tier %d: %d discovery candidates", tier + 1, len(candidates))
        ranked = sorted(candidates.values(), key=lambda candidate: -candidate.citations)
        shortlist = []
        verification_attempts = 0
        for candidate in ranked:
            if verification_attempts >= 50:
                break
            key = candidate.doi or candidate.url
            if key in examined or (tier == 2 and candidate.citations < 20):
                continue
            verification_attempts += 1
            try:
                paper = verify(http, candidate)
            except (SourceError, KeyError, ValueError, TypeError) as error:
                LOGGER.info("Candidate not verified (%s): %s", candidate.doi or "publisher page", error)
                continue
            rank = paper.rank(today)
            if rank is not None and rank <= tier:
                examined.add(key)
                shortlist.append(paper)
        shortlist.sort(key=lambda paper: (paper.kind == "journal_article", paper.publication_date,
                                          len(topics_for(paper.title, paper.abstract))), reverse=True)
        for paper in shortlist:
            result = acquire(http, index, directory, paper, today)
            downloaded += result == "downloaded"
            duplicate_count += result == "duplicate"
            if downloaded >= limit:
                break
        if downloaded >= limit:
            break
    LOGGER.info("Summary: %d successful queries, %d new PDFs, %d duplicates",
                completed_queries, downloaded, duplicate_count)
    return 0 if completed_queries else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--doi", type=normalize_doi, help="Verify and download a single known DOI")
    parser.add_argument("--limit", type=int, choices=range(1, 4), default=3)
    parser.add_argument("--index", type=Path, default=Path("research-data/index.json"))
    parser.add_argument("--pdf-dir", type=Path, default=Path("research-data/pdf"))
    parser.add_argument("--allow-host", action="append", default=[], help="Additional approved publisher host")
    args = parser.parse_args(argv)
    if args.doi == "":
        parser.error("--doi must contain a valid DOI")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    today = datetime.now(timezone.utc).date()
    http = PublicHTTP(args.allow_host)
    try:
        index = Index(args.index)
        if args.doi:
            if (entry := index.entries.get(f"doi:{args.doi}")) and entry["download_status"] in {
                "downloaded", "duplicate_content"
            }:
                LOGGER.info("Duplicate doi:%s already archived", args.doi)
                return 0
            paper = verify(http, Candidate(doi=args.doi))
            result = acquire(http, index, args.pdf_dir, paper, today)
            return 0 if result in {"downloaded", "duplicate"} else 1
        return discover(http, index, args.pdf_dir, today, args.limit, os.getenv("OPENALEX_API_KEY", ""))
    except (SourceError, OSError, KeyError, TypeError, ValueError) as error:
        if isinstance(error, NetworkError):
            LOGGER.error("Network unavailable: %s", error)
        elif isinstance(error, SourceError):
            LOGGER.error("Verification failed: %s", error)
        else:
            LOGGER.error("Run could not complete (%s)", type(error).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
