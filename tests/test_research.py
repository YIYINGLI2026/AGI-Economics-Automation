import io
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from research.__main__ import acquire, discover, main
from research.archive import Index, PdfError, download
from research.models import normalize_doi, topics_for
from research.notebooklm import PENDING_INTEGRATION
from research.sources import (
    CASES, DEFAULT_HOSTS, Candidate, NetworkError, NotFound, PublicHTTP, SourceError, check_url,
    crossref_search, openalex_search, publisher_list, verify,
)

DOI = "10.3386/w32487"
TITLE = "The Simple Macroeconomics of AI"
TODAY = date(2026, 11, 30)
PAGE, PDF = CASES[DOI]


def fixture_pdf(title=TITLE):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
    })
    content = DecodedStreamObject()
    content.set_data(f"BT /F1 15 Tf 15 600 Td ({title} - Daron Acemoglu) Tj ET".encode())
    page.replace_contents(content)
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


class Response(io.BytesIO):
    def __init__(self, data, url, headers=None):
        super().__init__(data)
        self.url = url
        self.headers = headers if headers is not None else {"Content-Length": str(len(data))}

    def geturl(self):
        return self.url


class FixtureHTTP:
    hosts = DEFAULT_HOSTS

    def __init__(self):
        self.calls = []
        self.pdf = fixture_pdf()
        self.title = TITLE
        self.author = "Daron Acemoglu"
        self.doi = DOI
        self.date = [[2024, 5, 13]]
        self.link = PAGE
        self.pdf_effective = PDF
        self.headers = None

    def json(self, url):
        self.calls.append(url)
        if url.startswith("https://api.openalex.org"):
            return {"results": [{"doi": f"https://doi.org/{DOI}", "cited_by_count": 70,
                                 "primary_location": {"landing_page_url": PAGE}}]}
        if "?" in url:
            return {"message": {"items": [{"DOI": DOI, "URL": PAGE}]}}
        return {"message": {
            "DOI": DOI, "title": [TITLE], "author": [{"given": "Daron", "family": "Acemoglu"}],
            "type": "report", "published": {"date-parts": self.date},
            "container-title": ["NBER Working Paper Series"],
            "abstract": "This model estimates AI productivity and economic growth.",
        }}

    def read(self, url):
        self.calls.append(url)
        if url.endswith("/discussion-papers"):
            return b'<a href="/publications/dp12345">Paper</a>', url
        if url.endswith("/dps"):
            return b'<a href="/publications/dp/12345/economic-research">Paper</a>', url
        html = f"""
        <meta name="citation_title" content="{self.title}">
        <meta name="citation_author" content="{self.author}">
        <meta name="citation_doi" content="{self.doi}">
        <meta name="citation_publication_date" content="{self.date[0][0]}">
        <meta name="citation_pdf_url" content="{PDF}">
        <meta name="description" content="A model of AI productivity.">
        """
        return html.encode(), self.link

    def open(self, url):
        self.calls.append(url)
        return Response(self.pdf, self.pdf_effective, self.headers)


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.http = FixtureHTTP()

    def test_acemoglu_end_to_end_and_persisted_rerun(self):
        index_path = self.root / "index.json"
        pdf_dir = self.root / "pdf"
        args = ["--doi", DOI, "--index", str(index_path), "--pdf-dir", str(pdf_dir)]
        with patch("research.__main__.PublicHTTP", return_value=self.http):
            with self.assertLogs("research", "INFO") as logs:
                self.assertEqual(main(args), 0)
            self.assertIn("SHA-256", "\n".join(logs.output))
            original = index_path.read_bytes()
            calls = list(self.http.calls)
            with self.assertLogs("research", "INFO") as logs:
                self.assertEqual(main(args), 0)
        self.assertIn("Duplicate", "\n".join(logs.output))
        self.assertEqual(self.http.calls, calls)
        self.assertEqual(index_path.read_bytes(), original)
        entry = json.loads(original)["papers"][f"doi:{DOI}"]
        self.assertEqual(entry["title"], TITLE)
        self.assertEqual(entry["authors"], ["Daron Acemoglu"])
        self.assertEqual(entry["publication_date"], "2024-05-13")
        self.assertEqual(entry["journal"], "")
        self.assertEqual(entry["series"], "NBER Working Paper Series")
        self.assertIsNone(entry["citations"])
        self.assertEqual(entry["kind"], "working_paper")
        self.assertEqual(entry["official_url"], PAGE)
        self.assertEqual(entry["pdf_url"], PDF)
        self.assertEqual(entry["download_status"], "downloaded")
        self.assertEqual(entry["notebooklm_import_status"], PENDING_INTEGRATION)
        self.assertIn("Economic Growth and Productivity", entry["research_topics"])
        self.assertEqual((pdf_dir / (entry["sha256"] + ".pdf")).read_bytes(), self.http.pdf)

    def test_discovery_adapters(self):
        start = date(2026, 11, 23)
        self.assertEqual(crossref_search(self.http, "AI productivity", start, TODAY,
                                        formal_only=True, prefix="10.3386")[0].doi, DOI)
        params = parse_qs(urlsplit(self.http.calls[-1]).query)
        self.assertIn("type:journal-article", params["filter"][0])
        self.assertIn("prefix:10.3386", params["filter"][0])
        result = openalex_search(self.http, "AI productivity", start, TODAY, "", important=True)[0]
        self.assertEqual((result.doi, result.url, result.citations), (DOI, PAGE, 70))
        self.assertEqual(publisher_list(self.http, "https://cepr.org/publications/discussion-papers"),
                         [Candidate(url="https://cepr.org/publications/dp12345")])
        self.assertEqual(publisher_list(self.http, "https://www.iza.org/publications/dps"),
                         [Candidate(url="https://www.iza.org/publications/dp/12345/economic-research")])

    def test_discovery_stops_at_requested_limit_and_prioritizes_recent_journal(self):
        paper = verify(self.http, Candidate(doi=DOI))
        recent = replace(paper, kind="journal_article", publication_date="2026-11-29")
        older = replace(paper, doi="10.1234/older", kind="journal_article", publication_date="2026-10-10")
        index = Index(self.root / "index.json")
        with (
            patch("research.__main__.crossref_search", return_value=[Candidate(older.doi), Candidate(DOI)]),
            patch("research.__main__.openalex_search", return_value=[]),
            patch("research.__main__.verify", side_effect=lambda http, candidate: (
                recent if candidate.doi == DOI else older
            )),
        ):
            self.assertEqual(discover(self.http, index, self.root / "pdf", TODAY, 1, ""), 0)
        self.assertEqual(list(index.entries), [f"doi:{DOI}"])

    def test_crossref_conflicts_reject_official_source(self):
        for field, value in {"title": "Different title", "author": "Someone Else",
                             "doi": "10.1234/different"}.items():
            with self.subTest(field=field):
                http = FixtureHTTP()
                setattr(http, field, value)
                with self.assertRaises(SourceError):
                    verify(http, Candidate(doi=DOI))

    def test_pdf_content_and_truncation(self):
        paper = verify(self.http, Candidate(doi=DOI))
        pdf_dir = self.root / "pdf"
        for payload, message in (
            (b"<html>Sign in</html>", "not a PDF"),
            (fixture_pdf()[:-20], "end marker"),
            (fixture_pdf("Different article"), "title does not match"),
        ):
            with self.subTest(message=message):
                self.http.pdf = payload
                with self.assertRaisesRegex(PdfError, message):
                    download(self.http, paper, pdf_dir)
        self.http.pdf = fixture_pdf()
        self.http.headers = {"Content-Length": str(len(self.http.pdf) + 1)}
        with self.assertRaisesRegex(PdfError, "length mismatch"):
            download(self.http, paper, pdf_dir)
        self.assertEqual(list(pdf_dir.iterdir()), [])

    def test_dedup_by_title_relation_and_hash(self):
        paper = verify(self.http, Candidate(doi=DOI))
        index = Index(self.root / "index.json")
        directory = self.root / "pdf"
        self.assertEqual(acquire(self.http, index, directory, paper, TODAY), "downloaded")
        alias = replace(paper, doi="10.1234/alias", title=TITLE.upper())
        self.assertEqual(index.duplicate(alias), f"doi:{DOI}")
        formal = replace(paper, doi="10.1234/formal", kind="journal_article", related_dois=[DOI])
        self.assertIsNone(index.duplicate(formal))
        self.assertEqual(acquire(self.http, index, directory, formal, TODAY), "duplicate_content")
        self.assertEqual(len(list(directory.glob("*.pdf"))), 1)
        record = Index(index.path).entries["doi:10.1234/formal"]
        self.assertEqual(record["download_status"], "duplicate_content")
        self.assertEqual(record["related_records"], [f"doi:{DOI}"])
        self.assertEqual(record["duplicate_of"], f"doi:{DOI}")

    def test_reject_non_public_hosts(self):
        for url in (
            "http://www.nber.org/paper.pdf", "https://elsewhere.example/paper.pdf",
            "https://user@www.nber.org/paper.pdf", "https://www.nber.org:8080/x",
        ):
            with self.subTest(url=url), self.assertRaises(NetworkError):
                check_url(url, DEFAULT_HOSTS)
        self.assertEqual(check_url(PDF, DEFAULT_HOSTS), "www.nber.org")
        self.http.pdf_effective = "https://www.aeaweb.org/article.pdf"
        paper = verify(self.http, Candidate(doi=DOI))
        with self.assertRaisesRegex(NetworkError, "away from the verified publisher"):
            download(self.http, paper, self.root / "pdf")

    def test_public_index_urls_strip_query_credentials(self):
        self.http.link = PAGE + "?token=sensitive&download=1"
        paper = verify(self.http, Candidate(doi=DOI))
        self.assertEqual(paper.official_url, PAGE + "?download=1")
        self.assertTrue(all("sensitive" not in url for url in paper.evidence))

    def test_recency_and_original_research_rules(self):
        paper = verify(self.http, Candidate(doi=DOI))
        formal = replace(paper, kind="journal_article", publication_date="2026-11-29")
        self.assertEqual(formal.rank(TODAY), 0)
        self.assertEqual(replace(formal, kind="working_paper").rank(TODAY), 0)
        self.assertEqual(replace(formal, publication_date="2026-11-02").rank(TODAY), 1)
        self.assertEqual(replace(paper, citations=30).rank(TODAY), 2)
        self.assertEqual(paper.rank(TODAY), 2)
        self.assertIsNone(replace(paper, publisher_id="").rank(TODAY))
        self.assertIsNone(replace(formal, title="Editorial: AI prices").rank(TODAY))
        self.assertIsNone(replace(formal, abstract="A personal view.").rank(TODAY))
        self.assertEqual(topics_for("Tourism demand", "accommodation prices"), [])
        self.assertIn("Leisure and Tourism Demand", topics_for("AI and Leisure", "Tourism demand"))
        self.assertEqual(normalize_doi(f"HTTPS://DOI.ORG/{DOI.upper()}"), DOI)

    def test_network_block_is_failure_not_empty_success(self):
        with (
            patch.object(self.http, "json", side_effect=NetworkError("api.crossref.org: denied")),
            patch.object(self.http, "read", side_effect=NetworkError("www.nber.org: HTTP 403")),
        ):
            with patch("research.__main__.PublicHTTP", return_value=self.http):
                with self.assertLogs("research", "ERROR") as logs:
                    self.assertEqual(main(["--doi", DOI, "--index", str(self.root / "index.json")]), 1)
        self.assertIn("Network unavailable", "\n".join(logs.output))
        self.assertFalse((self.root / "index.json").exists())

    def test_crossref_primary_location_without_doi_redirect(self):
        doi = "10.1234/ai"
        venue = "Journal of Political Economy"
        landing = "https://www.journals.uchicago.edu/doi/abs/10.1234/ai"
        self.http.link = landing
        self.http.doi = doi
        self.http.date = [[2026, 11, 23]]
        original_json = self.http.json

        def metadata(url):
            result = original_json(url)["message"]
            result.update(DOI=doi, type="journal-article", **{"container-title": [venue]})
            result["resource"] = {"primary": {"URL": landing}}
            return {"message": result}

        with patch.object(self.http, "json", side_effect=metadata):
            paper = verify(self.http, Candidate(doi))
        self.assertEqual(paper.official_url, landing)
        self.assertEqual(paper.journal, venue)
        self.assertFalse(any("://doi.org/" in url for url in self.http.calls))

    def test_datacite_after_confirmed_crossref_miss(self):
        doi = "10.5281/zenodo.123"
        landing = "https://zenodo.org/records/123"
        pdf = landing + "/files/paper.pdf"
        response = {"data": {"attributes": {
            "doi": doi, "url": landing, "publicationYear": 2026,
            "titles": [{"title": TITLE}], "creators": [{"name": "Acemoglu, Daron"}],
            "types": {"resourceTypeGeneral": "Text", "resourceType": "Working Paper"},
            "container": {"title": "Economic Research Working Papers"},
            "contentUrl": [pdf],
        }}}
        with (
            patch.object(self.http, "json", side_effect=[NotFound("Crossref: 404"), response]) as json_call,
            patch.object(self.http, "read", side_effect=NetworkError("zenodo.org: HTTP 403")),
        ):
            paper = verify(self.http, Candidate(doi, citations=0))
        self.assertIn("api.datacite.org", json_call.call_args.args[0])
        self.assertEqual((paper.kind, paper.series, paper.pdf_url, paper.citations),
                         ("working_paper", "Economic Research Working Papers", pdf, 0))

    def test_institutional_metadata_survives_registry_access_denial(self):
        with patch.object(self.http, "json", side_effect=NetworkError("Crossref: HTTP 403")) as registry:
            paper = verify(self.http, Candidate(DOI))
        registry.assert_called_once()
        self.assertEqual(paper.evidence, [PAGE])
        self.assertEqual(paper.series, "NBER Working Paper Series")
        self.assertIsNone(paper.citations)
        self.assertEqual(paper.pdf_url, PDF)

    def test_crossref_search_metadata_needs_no_second_request(self):
        registry_record = self.http.json("https://api.crossref.org/works/" + DOI)["message"]
        with patch.object(self.http, "json", side_effect=NetworkError("Crossref: HTTP 429")) as registry:
            paper = verify(self.http, Candidate(DOI, crossref_record=registry_record))
        registry.assert_not_called()
        self.assertEqual((paper.doi, paper.title, paper.pdf_url), (DOI, TITLE, PDF))

    def test_discover_admits_verified_paper_when_pdf_is_blocked(self):
        candidate = Candidate(DOI)
        paper = replace(verify(self.http, candidate), publication_date="2026-11-29")
        report_path = self.root / "report.json"
        index = Index(self.root / "index.json")
        queries = [("Fixture", lambda: [candidate])]
        with (
            patch("research.__main__.discovery_queries", return_value=queries),
            patch("research.__main__.verify", return_value=paper),
            patch.object(self.http, "open", side_effect=NetworkError("HTTP 403")),
        ):
            self.assertEqual(discover(self.http, index, self.root / "pdf", TODAY, 1, "", report_path), 0)
            results = json.loads((self.root / "verified-academic-literature.json").read_text())
            archive = json.loads((self.root / "downloaded-pdf-archive.json").read_text())
            counts = json.loads(report_path.read_text())
            # The second run must not admit the same pending paper again.
            self.assertEqual(discover(self.http, index, self.root / "pdf", TODAY, 1, "", report_path), 0)
        entry = results["papers"][0]
        self.assertEqual(entry, index.entries[f"doi:{DOI}"])
        self.assertEqual(entry["academic_screening_status"], "Accepted")
        self.assertEqual(entry["metadata_verification_status"], "Verified")
        self.assertEqual(entry["pdf_download_status"], "Pending Download")
        self.assertEqual(entry["notebooklm_import_status"], PENDING_INTEGRATION)
        self.assertTrue(entry["selection_reason"])
        self.assertEqual(archive["files"], [])
        self.assertEqual((counts["accepted"], counts["pdf_downloads"], counts["academic_rejections"]), (1, 0, 0))
        self.assertEqual(json.loads(report_path.read_text())["duplicates"], 1)

    def test_trusted_open_repository_fallback_is_validated(self):
        alternate = "https://zenodo.org/records/123/files/paper.pdf"
        untrusted = "https://untrusted.example/paper.pdf"
        paper = verify(self.http, Candidate(DOI, pdf_urls=(alternate, untrusted)))
        self.assertEqual(paper.pdf_options, (PDF, alternate))
        index = Index(self.root / "index.json")
        with patch.object(self.http, "open", side_effect=[
            NetworkError("NBER: HTTP 403"), Response(self.http.pdf, alternate)
        ]) as open_pdf:
            self.assertEqual(acquire(self.http, index, self.root / "pdf", paper, TODAY), "downloaded")
        self.assertEqual([call.args[0] for call in open_pdf.call_args_list], [PDF, alternate])
        self.assertEqual(index.entries[f"doi:{DOI}"]["pdf_url"], alternate)

    def test_policy_commentary_is_not_admitted(self):
        paper = verify(self.http, Candidate(DOI))
        commentary = replace(paper, title="Speech: AI and Economic Growth", publication_date="2026-11-29")
        self.assertIsNone(commentary.rank(TODAY))
        unverified_venue = replace(paper, kind="journal_article", journal="Unlisted Generic Journal",
                                   publisher_id="", publication_date="2026-11-29")
        self.assertIsNone(unverified_venue.rank(TODAY))

    def test_crossref_rate_limit_retries_after_short_wait(self):
        url = "https://api.crossref.org/works/" + DOI
        http = PublicHTTP()
        limit = HTTPError(url, 429, "Too Many Requests", {"Retry-After": "2"}, None)
        response = Response(b"{}", url)
        with (
            patch.object(http.opener, "open", side_effect=[limit, response]) as request,
            patch("research.sources.time.monotonic", return_value=100),
            patch("research.sources.time.sleep") as wait,
        ):
            self.assertEqual(http.json(url), {})
        self.assertEqual(request.call_count, 2)
        wait.assert_called_once_with(2)

    def test_discover_report_separates_academic_rejection_and_access_denial(self):
        irrelevant = Candidate("10.1234/clinical", title="AI for cancer detection",
                               abstract="We estimate screening model productivity.")
        blocked = Candidate("10.1234/blocked", title="AI and wages",
                            abstract="We estimate the effect of artificial intelligence on wages.")
        relevant = Candidate(DOI)
        paper = replace(verify(self.http, relevant), publication_date="2026-11-29")
        report_path = self.root / "diagnostics.json"
        index = Index(self.root / "index.json")

        def metadata(client, candidate):
            if candidate == blocked:
                raise NetworkError("Publisher: HTTP 403")
            self.assertEqual(candidate, relevant)
            return paper

        queries = [("Fixture", lambda: [irrelevant, blocked, relevant, relevant])]
        with (
            patch("research.__main__.discovery_queries", return_value=queries),
            patch("research.__main__.verify", side_effect=metadata),
        ):
            self.assertEqual(discover(self.http, index, self.root / "pdf", TODAY, 1, "", report_path), 0)
        counts = json.loads(report_path.read_text())
        self.assertGreater(counts["total_candidates"], counts["unique_candidates"])
        for key, expected in {"unique_candidates": 3, "relevance_passed": 2, "verified": 1,
                              "network_blocked": 1, "academic_rejections": 1, "accepted": 1,
                              "duplicates": 0, "pdf_downloads": 1}.items():
            self.assertEqual(counts[key], expected, key)


if __name__ == "__main__":
    unittest.main()
