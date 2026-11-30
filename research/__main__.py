"""Run a bounded scholarly search or verify one known DOI."""

import argparse
import json
import logging
import os
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .archive import Index, download, paper_key
from .models import RECENT_WINDOWS, discovery_start, economics_relevant, normalize_doi, relevance_grade, topics_for
from .sources import (
    Candidate, NetworkError, PublicHTTP, SERIES_LISTS, SourceError, is_landing, series_identity,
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


def acquire(http, index, directory, paper, today, reason=None):
    key = paper_key(paper)
    if existing := index.duplicate(paper):
        LOGGER.info("Duplicate %s matches %s", key, existing)
        return "duplicate"

    fields = {"selection_reason": reason} if reason else {}
    if reason:
        index.record(paper, today, "pending_download", **fields)
    status = "network_blocked" if paper.access_issue else "not_available"
    options = paper.pdf_options or ((paper.pdf_url,) if paper.pdf_url else ())
    for url in options:
        source = replace(paper, pdf_url=url)
        try:
            digest, size = download(http, source, directory)
        except NetworkError as error:
            status = "network_blocked"
            LOGGER.warning("PDF access blocked for %s: %s", key, error)
            continue
        except SourceError as error:
            if status != "network_blocked":
                status = "download_failed"
            LOGGER.warning("PDF unavailable for %s: %s", key, error)
            continue
        if existing := index.hash_owner(digest):
            index.record(source, today, "duplicate_content", sha256=digest, duplicate_of=existing, **fields)
            LOGGER.info("Identical PDF %s already indexed by %s", key, existing)
            return "duplicate_content"
        index.record(source, today, "downloaded", sha256=digest, pdf_bytes=size, **fields)
        LOGGER.info("Downloaded %s | %s | %d bytes | SHA-256 %s", key, paper.title, size, digest)
        return "downloaded"
    index.record(paper, today, "pending_download", pdf_pending_reason=status, **fields)
    LOGGER.info("Pending Download for %s (%s)", key, status)
    return status


def selection_reason(paper, rank):
    recency = ("最近 7 天", "最近 30 天", "近 3 年重要研究")[rank]
    topics = "、".join(topics_for(paper.title, paper.abstract)[:3])
    venue = paper.journal or paper.series or paper.kind
    research_types = {"journal_article": "期刊研究", "working_paper": "工作论文", "preprint": "预印本"}
    return f"A级直接影响研究 · {recency} · {research_types[paper.kind]}（{venue}）· 研究主题：{topics}"


def write_results(directory, literature, archive):
    directory.mkdir(parents=True, exist_ok=True)
    for filename, field, items in (
        ("verified-academic-literature.json", "papers", literature),
        ("downloaded-pdf-archive.json", "files", archive),
    ):
        (directory / filename).write_text(
            json.dumps({field: items}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


def merge_candidate(previous, incoming):
    if previous is None:
        return incoming
    links = (previous.url, incoming.url)
    url = next((link for link in links if series_identity(link)),
               next((link for link in links if is_landing(link)), ""))
    return replace(
        previous, url=url, citations=(incoming.citations if incoming.citations is not None else previous.citations),
        title=previous.title or incoming.title,
        abstract=incoming.abstract if len(incoming.abstract) > len(previous.abstract) else previous.abstract,
        venue=previous.venue or incoming.venue,
        pdf_urls=tuple(dict.fromkeys((*previous.pdf_urls, *incoming.pdf_urls))),
        crossref_record=previous.crossref_record or incoming.crossref_record,
    )


def discovery_queries(http, start, today, tier, api_key):
    for query in QUERY_TERMS:
        yield "Crossref", lambda query=query: crossref_search(
            http, query, start, today, formal_only=tier == 0
        )
        yield "OpenAlex", lambda query=query: openalex_search(
            http, query, start, today, api_key, important=tier == 2
        )
    if tier == 0:
        yield "Crossref", lambda: crossref_search(
            http, "artificial intelligence economics", start, today, prefix="10.3386"
        )
        for url in SERIES_LISTS:
            yield urlsplit(url).hostname, lambda url=url: publisher_list(http, url)


def discover(http, index, directory, today, limit, api_key, report=None, results_dir=None):
    disabled = set()
    source_queries = defaultdict(int)
    source_failures = {}
    blocked_reasons = {}
    candidates = {}
    screened = {}
    outcomes = defaultdict(set)
    grades = {}
    totals = defaultdict(int)
    literature = []
    archive = {}
    windows = (today - RECENT_WINDOWS[0], today - RECENT_WINDOWS[1], discovery_start(today))
    for tier, start in enumerate(windows):
        keys = {key for key, (_, paper) in screened.items() if paper is not None}
        for name, search in discovery_queries(http, start, today, tier, api_key):
            if name in disabled:
                continue
            try:
                batch = search()
            except (SourceError, KeyError, TypeError, ValueError) as error:
                LOGGER.warning("%s discovery unavailable: %s", name, error)
                source_failures[name] = str(error) if isinstance(error, NetworkError) else type(error).__name__
                disabled.add(name)
                continue
            totals["successful_queries"] += 1
            source_queries[name] += 1
            totals["total_candidates"] += len(batch)
            for candidate in batch:
                key = candidate.key
                keys.add(key)
                candidates[key] = merge_candidate(candidates.get(key), candidate)
        LOGGER.info("Tier %d: %d distinct discovery candidates", tier + 1, len(keys))
        ranked = sorted(keys, key=lambda key: (
            candidates[key].preferred_source(), economics_relevant(candidates[key].title, candidates[key].abstract),
            len(topics_for(candidates[key].title, '')), candidates[key].citations or 0, key,
        ), reverse=True)
        shortlist = []
        for key in ranked:
            if key in outcomes["considered_for_download"]:
                continue
            candidate = candidates[key]
            previous, paper = screened.get(key, (None, None))
            if previous != candidate:
                for metric in ("network_blocked", "academic_rejections", "relevance_passed", "verified"):
                    outcomes[metric].discard(key)
                blocked_reasons.pop(key, None)
                grades.pop(key, None)
                screened[key] = candidate, None
                if candidate.title and candidate.abstract:
                    if not economics_relevant(candidate.title, candidate.abstract):
                        outcomes["academic_rejections"].add(key)
                        continue
                    outcomes["relevance_passed"].add(key)
                try:
                    paper = verify(http, candidate)
                except NetworkError as error:
                    outcomes["network_blocked"].add(key)
                    blocked_reasons[key] = str(error)
                    LOGGER.info("Candidate access blocked (%s): %s", key, error)
                    continue
                except (SourceError, KeyError, ValueError, TypeError) as error:
                    outcomes["academic_rejections"].add(key)
                    LOGGER.info("Candidate metadata rejected (%s): %s", key, error)
                    continue
                outcomes["verified"].add(key)
                grades[key] = relevance_grade(paper.title, paper.abstract)
                if not economics_relevant(paper.title, paper.abstract):
                    outcomes["relevance_passed"].discard(key)
                    if paper.access_issue and not paper.abstract:
                        outcomes["network_blocked"].add(key)
                        blocked_reasons[key] = paper.access_issue
                    else:
                        outcomes["academic_rejections"].add(key)
                    continue
                outcomes["relevance_passed"].add(key)
                screened[key] = candidate, paper
            if paper is None:
                continue
            rank = paper.rank(today)
            if rank is None:
                if paper.access_issue and not paper.abstract:
                    outcomes["network_blocked"].add(key)
                    blocked_reasons[key] = paper.access_issue
                else:
                    outcomes["academic_rejections"].add(key)
            elif rank <= tier:
                shortlist.append((key, paper, rank))
        shortlist.sort(key=lambda value: (
            -value[2], value[1].reputable_source(), value[1].kind == "journal_article",
            value[1].publication_date, len(topics_for(value[1].title, value[1].abstract)),
        ), reverse=True)
        for key, paper, rank in shortlist:
            outcomes["considered_for_download"].add(key)
            if existing := index.duplicate(paper, include_pending=True):
                LOGGER.info("Already indexed %s matches %s", key, existing)
                outcomes["duplicates"].add(key)
                continue
            reason = selection_reason(paper, rank)
            status = acquire(http, index, directory, paper, today, reason=reason)
            entry = index.entries[paper_key(paper)]
            literature.append(entry)
            outcomes["accepted"].add(key)
            if status in {"downloaded", "duplicate_content"}:
                outcomes["pdf_downloads"].add(key)
            if status in {"duplicate", "duplicate_content"}:
                outcomes["duplicates"].add(key)
            if status in {"downloaded", "duplicate_content"}:
                filename = entry["sha256"] + ".pdf"
                archive.setdefault(entry["sha256"], {"doi": paper.doi, "title": paper.title, "filename": filename,
                                "sha256": entry["sha256"], "bytes": (directory / filename).stat().st_size,
                                "source_url": entry["pdf_url"]})
            if status in {"network_blocked", "not_available", "download_failed"}:
                outcomes[status].add(key)
                if status == "network_blocked":
                    blocked_reasons[key] = paper.access_issue or "PDF request blocked"
            if len(outcomes["accepted"]) >= limit:
                break
        if len(outcomes["accepted"]) >= limit:
            break
    restrictions = defaultdict(int)
    for reason in blocked_reasons.values():
        restrictions[reason] += 1
    summary = {
        "successful_queries": totals["successful_queries"],
        "total_candidates": totals["total_candidates"],
        "unique_candidates": len(candidates),
        **{key: len(outcomes[key]) for key in (
            "relevance_passed", "verified", "academic_rejections", "network_blocked",
            "pdf_downloads", "duplicates", "accepted", "not_available", "download_failed",
        )},
        "not_evaluated": len(candidates) - len(screened),
        "verified_relevance_grades": {grade: sum(value == grade for value in grades.values()) for grade in "ABC"},
        "queries_by_source": dict(source_queries),
        "source_failures": source_failures,
        "access_reasons": dict(restrictions),
    }
    if report is not None:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    if results_dir is not None or report is not None:
        write_results(results_dir or report.parent, literature, list(archive.values()))
    LOGGER.info("Discover summary: %s", json.dumps(summary, sort_keys=True))
    return 0 if totals["successful_queries"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--doi", type=normalize_doi, help="Verify and download a single known DOI")
    parser.add_argument("--limit", type=int, choices=range(1, 4), default=3)
    parser.add_argument("--index", type=Path, default=Path("research-data/index.json"))
    parser.add_argument("--pdf-dir", type=Path, default=Path("research-data/pdf"))
    parser.add_argument("--results-dir", type=Path, help="Write separate literature and PDF manifests")
    parser.add_argument("--report", type=Path, help="Write Discover counts as JSON")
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
            return 0 if result in {"downloaded", "duplicate", "duplicate_content"} else 1
        return discover(http, index, args.pdf_dir, today, args.limit,
                        os.getenv("OPENALEX_API_KEY", ""), args.report,
                        args.results_dir or (args.report.parent if args.report else args.index.parent))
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
