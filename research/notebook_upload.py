"""One-shot Gemini Notebook API verification using personal user ADC."""

import argparse
import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import quote

from .models import canonical

API_ROOT = "https://notebook.googleapis.com"
NOTEBOOK_TITLE = "AGI/AAI Economics Research Library"
PAPER_TITLE = "The Simple Macroeconomics of AI"
PAPER_DOI = "10.3386/w32487"
PAPER_BYTES = 819848
PAPER_SHA256 = "ffb04f119539228da2db0699530425e56e815c890b6ebe7b5c932675e2eebdb0"
WRITE_SCOPE = "https://www.googleapis.com/auth/notebook"
NOTEBOOK_RESOURCE = r"notebooks/[^/]+"
SOURCE_RESOURCE = r"notebooks/[^/]+/sources/[^/]+"


class VerificationError(Exception):
    """A safe diagnostic that may be shown without credentials."""


def resource_path(name, pattern):
    if (not isinstance(name, str) or not re.fullmatch(pattern, name)
            or any(part in {".", ".."} for part in name.split("/"))):
        raise VerificationError("Google returned an unexpected resource name")
    return "/".join(quote(part, safe="") for part in name.split("/"))


def checked_pdf(path):
    with path.open("rb") as stream:
        data = stream.read(PAPER_BYTES + 1)
    if len(data) != PAPER_BYTES or hashlib.sha256(data).hexdigest() != PAPER_SHA256:
        raise VerificationError("PDF differs from the verified Acemoglu original; upload canceled")
    return data


class NotebookClient:
    def __init__(self, session, project):
        self.session = session
        self.project = project

    def request(self, method, resource, *, params=None, pdf=None):
        from requests.exceptions import ConnectionError, ProxyError, RequestException, Timeout

        headers = {"x-goog-user-project": self.project}
        if pdf is not None:
            headers["Content-Type"] = "application/pdf"
        try:
            response = self.session.request(
                method, API_ROOT + resource, params=params, data=pdf, headers=headers,
                timeout=30, allow_redirects=False,
            )
        except ProxyError:
            raise VerificationError("Proxy connection rejected; no Google API permission result") from None
        except (ConnectionError, Timeout):
            raise VerificationError("Connection failed or timed out; check access before retrying") from None
        except RequestException:
            raise VerificationError("Request could not complete") from None

        if not 200 <= response.status_code < 300:
            status, reasons = "", []
            try:
                error = response.json().get("error", {})
                status = error.get("status", "")
                reasons = [detail.get("reason", "") for detail in error.get("details", [])
                           if detail.get("@type") == "type.googleapis.com/google.rpc.ErrorInfo"]
            except (ValueError, AttributeError, TypeError):
                pass
            tokens = [token for token in (status, *reasons)
                      if isinstance(token, str) and re.fullmatch("[A-Z][A-Z0-9_]{1,63}", token)]
            boundary = "Google API" if tokens else "HTTP response without Google error details"
            raise VerificationError(f"{boundary} {response.status_code} {' '.join(tokens)}".rstrip())
        try:
            return response.json()
        except ValueError:
            raise VerificationError("Google API returned a non-JSON success response") from None

    def pages(self, resource, field):
        token = ""
        previous = set()
        while True:
            query = {"pageSize": 100}
            if token:
                query["pageToken"] = token
            result = self.request("GET", resource, params=query)
            yield from result.get(field, ())
            token = result.get("nextPageToken")
            if not token:
                return
            if token in previous:
                raise VerificationError("Google repeated a pagination token")
            previous.add(token)

    def find_target(self):
        matches = [item for item in self.pages("/v1/notebooks", "notebooks")
                   if item.get("displayName") == NOTEBOOK_TITLE]
        if len(matches) != 1:
            raise VerificationError(f"Expected one existing notebook with the exact title; found {len(matches)}")
        return resource_path(matches[0]["name"], NOTEBOOK_RESOURCE)

    def sources(self, notebook):
        return self.pages(f"/v1/{notebook}/sources", "sources")

    def upload(self, notebook, pdf):
        return self.request(
            "POST", f"/upload/v1/{notebook}/sources:upload",
            params={"uploadType": "media", "source.displayName": PAPER_TITLE}, pdf=pdf,
        )["source"]


def matching_source(source):
    title = canonical(source.get("displayName") or "")
    url = source.get("originalUrl") or ""
    return (
        canonical(PAPER_TITLE) in title or "w32487" in title.split()
        or bool(re.search(r"(?:/|=)w32487(?:[/.?#&]|$)", url, flags=re.I))
    )


def verify_single(client, pdf=None, *, timeout=180):
    notebook = client.find_target()
    matches = [source for source in client.sources(notebook) if matching_source(source)]
    if len(matches) > 1:
        raise VerificationError("Multiple possible copies found; inspect the notebook before uploading")
    if pdf is None:
        return {"target_found": True, "matching_sources": len(matches), "upload_attempted": False}

    source = matches[0] if matches else client.upload(notebook, pdf)
    name = source["name"]
    source_name = resource_path(name, SOURCE_RESOURCE)
    if not source_name.startswith(f"{notebook}/sources/"):
        raise VerificationError("Upload or list returned a source outside the target notebook")
    end = time.monotonic() + timeout
    while True:
        current = client.request("GET", f"/v1/{source_name}")
        if current.get("name") != name:
            raise VerificationError("GetSource returned a different resource")
        state = current.get("state")
        if state == "ACTIVE":
            break
        if state in {"FAILED", "DELETING"}:
            raise VerificationError(f"Source processing ended with state {state}")
        if time.monotonic() >= end:
            raise VerificationError("Processing deadline exceeded; rerun listing before attempting another upload")
        time.sleep(3)
    if not matches and current.get("displayName") != PAPER_TITLE:
        raise VerificationError("ACTIVE source display name differs from the requested title")
    if not any(item.get("name") == name for item in client.sources(notebook)):
        raise VerificationError("ACTIVE source was absent from the target notebook's source list")
    return {
        "doi": PAPER_DOI,
        "notebook_title": NOTEBOOK_TITLE,
        "source_display_name": current.get("displayName", ""),
        "source_state": "ACTIVE",
        "listed_in_target": True,
        "uploaded_this_run": not matches,
        "uploaded_pdf_sha256": PAPER_SHA256 if not matches else None,
        "content_check": "Pending human verification",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="API-enabled Google Cloud quota project")
    parser.add_argument("--upload", type=Path, metavar="PDF", help="Upload the verified Acemoglu PDF once")
    args = parser.parse_args(argv)
    try:
        import google.auth
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2.credentials import Credentials
    except ImportError:
        parser.exit(1, "Install requirements-notebook.txt before running this command.\n")

    try:
        pdf = checked_pdf(args.upload) if args.upload else None
        credentials, _ = google.auth.default(scopes=[WRITE_SCOPE], quota_project_id=args.project)
        if not isinstance(credentials, Credentials):
            raise VerificationError("Personal Google user Application Default Credentials are required")
        with AuthorizedSession(credentials, max_refresh_attempts=0) as session:
            try:
                result = verify_single(NotebookClient(session, args.project), pdf)
            except VerificationError as error:
                if pdf is not None:
                    raise VerificationError(f"{error}; inspect the existing notebook before another upload") from None
                raise
    except GoogleAuthError:
        parser.exit(1, "Google ADC authentication or refresh failed. Check local login and OAuth permissions.\n")
    except (VerificationError, OSError, KeyError, TypeError, AttributeError) as error:
        detail = str(error) if isinstance(error, VerificationError) else type(error).__name__
        parser.exit(1, f"Notebook verification stopped: {detail}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
