import tempfile
import unittest
from collections import deque
from pathlib import Path
from unittest.mock import patch

from research.notebook_upload import (
    NOTEBOOK_TITLE, PAPER_TITLE, NotebookClient, VerificationError, checked_pdf, verify_single,
)

NOTEBOOK = {"name": "notebooks/target", "displayName": NOTEBOOK_TITLE}
SOURCE = {"name": "notebooks/target/sources/one", "displayName": PAPER_TITLE, "state": "ACTIVE"}


class FixtureClient(NotebookClient):
    def __init__(self, responses):
        self.responses = deque(responses)
        self.calls = []

    def request(self, method, resource, *, params=None, pdf=None):
        self.calls.append((method, resource, params, pdf))
        return self.responses.popleft()


class NotebookUploadTests(unittest.TestCase):
    def test_official_upload_and_active_list_verification(self):
        client = FixtureClient([
            {"notebooks": [], "nextPageToken": "next"},
            {"notebooks": [NOTEBOOK]},
            {"sources": []},
            {"source": {**SOURCE, "state": "PROCESSING"}},
            {**SOURCE, "state": "PROCESSING"},
            SOURCE,
            {"sources": [SOURCE]},
        ])
        with patch("research.notebook_upload.time.sleep"):
            result = verify_single(client, b"%PDF-fixture")
        self.assertEqual(client.calls[1][2]["pageToken"], "next")
        self.assertEqual([call for call in client.calls if call[0] == "POST"], [
            ("POST", "/upload/v1/notebooks/target/sources:upload",
             {"uploadType": "media", "source.displayName": PAPER_TITLE}, b"%PDF-fixture")
        ])
        self.assertEqual(result["source_state"], "ACTIVE")
        self.assertTrue(result["listed_in_target"])
        self.assertEqual(result["content_check"], "Pending human verification")

    def test_upload_is_skipped_for_existing_source(self):
        client = FixtureClient([
            {"notebooks": [NOTEBOOK]}, {"sources": [SOURCE]}, SOURCE, {"sources": [SOURCE]},
        ])
        result = verify_single(client, b"fixture")
        self.assertFalse(result["uploaded_this_run"])
        self.assertIsNone(result["uploaded_pdf_sha256"])
        self.assertTrue(all(call[0] == "GET" for call in client.calls))

    def test_preflight_has_no_writes_and_ambiguous_notebook_stops(self):
        client = FixtureClient([{"notebooks": [NOTEBOOK]}, {"sources": [SOURCE]}])
        self.assertEqual(verify_single(client)["matching_sources"], 1)
        self.assertTrue(all(call[0] == "GET" for call in client.calls))
        ambiguous = FixtureClient([{"notebooks": [NOTEBOOK, {**NOTEBOOK, "name": "notebooks/other"}]}])
        with self.assertRaisesRegex(VerificationError, "found 2"):
            verify_single(ambiguous, b"fixture")
        self.assertEqual(len(ambiguous.calls), 1)

    def test_wrong_pdf_never_reaches_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wrong.pdf"
            path.write_bytes(b"%PDF-wrong")
            with self.assertRaisesRegex(VerificationError, "differs"):
                checked_pdf(path)

    def test_failed_processing_is_reported_without_retrying_upload(self):
        client = FixtureClient([
            {"notebooks": [NOTEBOOK]}, {"sources": []}, {"source": SOURCE}, {**SOURCE, "state": "FAILED"},
        ])
        with self.assertRaisesRegex(VerificationError, "FAILED"):
            verify_single(client, b"fixture")
        self.assertEqual(sum(call[0] == "POST" for call in client.calls), 1)
