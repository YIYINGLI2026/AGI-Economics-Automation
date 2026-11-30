import hashlib
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest.mock import patch

from research.__main__ import discover
from research.archive import Index
from research.handoff import prepare
from research.models import relevance_grade
from research.sources import Candidate, SourceError
from test_research import DOI, PAGE, PDF, TITLE, FixtureHTTP, verify


class HandoffTests(unittest.TestCase):
    def test_archival_packet_checks_exact_bytes(self):
        http = FixtureHTTP()
        paper = verify(http, Candidate(DOI))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            digest = hashlib.sha256(http.pdf).hexdigest()
            record = paper.index_entry(date(2026, 11, 30))
            record.update(download_status="downloaded", sha256=digest, pdf_bytes=len(http.pdf))
            index = root / "index.json"
            index.write_text(json.dumps({"papers": {f"doi:{DOI}": record}}))
            result = prepare(index, DOI, root / "handoff", http=http)
            manifest = json.loads((root / "handoff/archive-manifest.json").read_text())
            self.assertEqual((manifest["title"], manifest["doi"], manifest["original_url"],
                              manifest["source_pdf_url"], manifest["sha256"]), (TITLE, DOI, PAGE, PDF, digest))
            original = root / "handoff" / result["filename"]
            self.assertEqual(prepare(index, DOI, root / "readback", pdf=original), manifest)
            bad = root / "changed.pdf"
            bad.write_bytes(http.pdf + b" ")
            with self.assertRaisesRegex(SourceError, "SHA-256"):
                prepare(index, DOI, root / "invalid", pdf=bad)
            self.assertFalse((root / "invalid").exists())

    def test_a_b_c_grade_uses_direct_effects(self):
        examples = [
            (TITLE, "", "A"),
            ("Generative AI and Wages", "We estimate effects in linked employer data.", "A"),
            ("Work after automation", "We estimate how AI adoption affects employment and hourly wages.", "A"),
            ("Labor Market Effects of LLMs", "We estimate effects in linked employer data.", "A"),
            ("Financial Fundamentals and Stock Prices of Chinese AI-Related Firms", "", "B"),
            ("Forecasting Wages Using Machine Learning", "", "B"),
            ("AI methods in local economic policy", "An overview of policy and innovation.", "B"),
            ("AI in cancer detection", "We analyze data from a clinical study.", "C"),
            ("Speech: The Macroeconomics of AI", "", "C"),
        ]
        for title, abstract, expected in examples:
            with self.subTest(title=title):
                self.assertEqual(relevance_grade(title, abstract), expected)

    def test_discover_leaves_slots_empty_when_only_b_grade_qualifies(self):
        http = FixtureHTTP()
        candidate = Candidate(DOI)
        paper = replace(verify(http, candidate), publication_date="2026-11-29",
                        title="AI adoption in corporate finance",
                        abstract="We estimate AI-related stock prices using market data and discuss productivity.")
        self.assertEqual(relevance_grade(paper.title, paper.abstract), "B")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            index = Index(output / "index.json")
            with (
                patch("research.__main__.discovery_queries", return_value=[("Fixture", lambda: [candidate])]),
                patch("research.__main__.verify", return_value=paper),
            ):
                self.assertEqual(discover(http, index, output / "pdf", date(2026, 11, 30),
                                          3, "", output / "report.json"), 0)
            report = json.loads((output / "report.json").read_text())
            self.assertEqual(report["verified_relevance_grades"], {"A": 0, "B": 1, "C": 0})
            self.assertEqual(report["accepted"], 0)
            self.assertEqual(index.entries, {})
