"""Public scholarly search and publisher metadata verification."""

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .models import Paper, canonical, date_parts, normalize_doi, plain

CROSSREF = "https://api.crossref.org/works"
OPENALEX = "https://api.openalex.org/works"
CASES = {
    "10.3386/w32487": (
        "https://www.nber.org/papers/w32487",
        "https://www.nber.org/system/files/working_papers/w32487/w32487.pdf",
    ),
}
SERIES = {
    "nber.org": ("NBER", r"/papers/(w\d+)(?:/|$)"),
    "cepr.org": ("CEPR", r"/publications/dp(\d+)(?:/|$)"),
    "iza.org": ("IZA", r"/publications/dp/(\d+)(?:/|$)"),
}
SERIES_LISTS = (
    "https://cepr.org/publications/discussion-papers",
    "https://www.iza.org/publications/dps",
)
DEFAULT_HOSTS = {
    "api.crossref.org", "api.openalex.org", "doi.org",
    "www.nber.org", "nber.org", "cepr.org", "www.cepr.org",
    "www.iza.org", "iza.org", "docs.iza.org", "ftp.iza.org",
    "www.aeaweb.org", "academic.oup.com", "www.cambridge.org",
    "www.sciencedirect.com", "link.springer.com", "www.nature.com",
    "onlinelibrary.wiley.com", "www.tandfonline.com", "www.journals.uchicago.edu",
    "direct.mit.edu",
}
CATALOG_HOSTS = {"api.crossref.org", "api.openalex.org", "doi.org"}


class SourceError(Exception):
    pass


class NetworkError(SourceError):
    """Connectivity, HTTP rejection or policy denial."""


class Redirects(HTTPRedirectHandler):
    def __init__(self, hosts):
        self.hosts = hosts

    def redirect_request(self, request, fp, code, msg, headers, newurl):
        check_url(newurl, self.hosts)
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def check_url(url: str, hosts: set[str]) -> str:
    hostname = None
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        if (parsed.scheme == "https" and parsed.hostname in hosts
                and parsed.username is None and parsed.password is None
                and parsed.port in (None, 443)):
            return parsed.hostname
    except ValueError:
        pass
    raise NetworkError(f"URL outside allowed HTTPS hosts: {hostname or 'unknown'}")


def public_reference(url):
    """Exclude credential-bearing query strings from the persistent index."""
    parsed = urlsplit(url)
    if parsed.username is not None or parsed.password is not None:
        raise SourceError("URL contains user information")
    safe_query = [
        (key, value) for key, value in parse_qsl(parsed.query)
        if (key == "id" and normalize_doi(value))
        or (key == "download" and value in {"1", "true"})
    ]
    return parsed._replace(query=urlencode(safe_query), fragment="").geturl()


class PublicHTTP:
    def __init__(self, additional_hosts=()):
        self.hosts = DEFAULT_HOSTS | set(additional_hosts)
        self.opener = build_opener(Redirects(self.hosts))
        self.unavailable = set()

    def open(self, url):
        host = check_url(url, self.hosts)
        if host in self.unavailable:
            raise NetworkError(f"{host}: unavailable earlier in this run")
        try:
            return self.opener.open(Request(url, headers={"User-Agent": "AGI-Economics-Automation/0.1"}), timeout=20)
        except HTTPError as error:
            error.close()
            if error.code == 429:
                self.unavailable.add(host)
            raise NetworkError(f"{host}: HTTP {error.code}") from None
        except (URLError, TimeoutError):
            self.unavailable.add(host)
            raise NetworkError(f"{host}: network connection failed") from None

    def read(self, url, limit=5 * 1024 * 1024):
        try:
            with self.open(url) as response:
                data = response.read(limit + 1)
                effective = response.geturl()
        except (TimeoutError, OSError):
            raise NetworkError(f"{urlsplit(url).hostname}: incomplete response") from None
        if len(data) > limit:
            raise SourceError("Response exceeds size limit")
        return data, effective

    def json(self, url):
        data, _ = self.read(url)
        try:
            return json.loads(data)
        except (ValueError, UnicodeError):
            raise SourceError("Invalid JSON response") from None


class CitationPage(HTMLParser):
    def __init__(self, data: bytes):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.links = []
        self.feed(data.decode("utf-8", errors="replace"))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta":
            key = (attrs.get("name") or attrs.get("property") or "").lower()
            value = attrs.get("content") or ""
            if key and value:
                self.meta.setdefault(key, []).append(value)
        if tag in {"a", "link"} and attrs.get("href"):
            self.links.append(attrs["href"])

    def values(self, *keys):
        for key in keys:
            if self.meta.get(key):
                return self.meta[key]
        return []

    def first(self, *keys):
        return next(iter(self.values(*keys)), "")


@dataclass(frozen=True)
class Candidate:
    doi: str = ""
    url: str = ""
    citations: int = 0


def series_identity(url: str) -> str:
    hostname = urlsplit(url).hostname or ""
    entry = SERIES.get(hostname.removeprefix("www."))
    if entry:
        label, pattern = entry
        if match := re.match(pattern, urlsplit(url).path):
            return f"{label}:{match[1]}"
    return ""


def doi_url(doi: str) -> str:
    return f"https://doi.org/{quote(doi, safe='/')}"


def crossref_search(http, topic, start, end, *, formal_only=False, prefix=None):
    filters = [f"from-pub-date:{start}", f"until-pub-date:{end}"]
    if formal_only:
        filters.append("type:journal-article")
    if prefix:
        filters.append(f"prefix:{prefix}")
    params = {"query.bibliographic": topic, "filter": ",".join(filters), "rows": 8}
    records = http.json(f"{CROSSREF}?{urlencode(params)}")["message"]["items"]
    return [Candidate(doi=doi, url=record.get("URL", ""))
            for record in records if (doi := normalize_doi(record.get("DOI", "")))]


def openalex_search(http, topic, start, end, api_key, *, important=False):
    params = {
        "search": topic,
        "filter": f"from_publication_date:{start},to_publication_date:{end}",
        "per-page": 8,
        "select": "doi,cited_by_count,primary_location,locations",
    }
    if api_key:
        params["api_key"] = api_key
    if important:
        params["sort"] = "cited_by_count:desc"
    records = http.json(f"{OPENALEX}?{urlencode(params)}")["results"]
    candidates = []
    for record in records:
        doi = normalize_doi(record.get("doi") or "")
        locations = [record.get("primary_location") or {}, *(record.get("locations") or [])]
        location = next((item["landing_page_url"] for item in locations
                         if series_identity(item.get("landing_page_url") or "")), "")
        if doi or location:
            candidates.append(Candidate(doi, location, record.get("cited_by_count") or 0))
    return candidates


def publisher_list(http, url):
    data, effective = http.read(url)
    links = dict.fromkeys(urljoin(effective, link) for link in CitationPage(data).links)
    # The publisher landing page is verified individually before a PDF is selected.
    return [Candidate(url=link) for link in links if series_identity(link)][:20]


def crossref_paper(http, doi):
    record = http.json(f"{CROSSREF}/{quote(doi, safe='/')}")["message"]
    if normalize_doi(record.get("DOI", "")) != doi:
        raise SourceError("Crossref returned a different DOI")
    title = plain(next(iter(record.get("title") or []), ""))
    authors = [" ".join(filter(None, (author.get("given"), author.get("family"))))
               for author in record.get("author") or []]
    authors = [author for author in authors if author]
    if doi.startswith("10.3386/w"):
        kind = "working_paper"
    elif record.get("type") == "journal-article":
        kind = "journal_article"
    elif record.get("type") == "posted-content":
        kind = "working_paper" if record.get("subtype") == "working-paper" else "preprint"
    else:
        kind = "other"
    dates = [date_parts(record, key) for key in ("published-online", "published-print")]
    published = min(filter(None, dates), default=date_parts(record, "published", "issued"))
    journal = next(iter(record.get("container-title") or []), "")
    relationships = {"is-preprint-of", "has-preprint", "is-version-of", "has-version",
                     "is-manuscript-of", "is-identical-to"}
    related = sorted({normalized for name, records in (record.get("relation") or {}).items()
                      if name in relationships for item in records if item.get("id-type") == "doi"
                      if (normalized := normalize_doi(item.get("id", ""))) and normalized != doi})
    abstract = plain(record.get("abstract") or "")
    pdfs = [link["URL"] for link in record.get("link") or [] if link.get("URL")
            and link.get("content-type") == "application/pdf"]
    return Paper(
        title, authors, published, journal, doi, doi_url(doi), "", kind,
        abstract, related, [f"{CROSSREF}/{quote(doi, safe='/')}"],
    ), pdfs


def page_date(page):
    value = page.first("citation_publication_date", "citation_date", "dc.date")
    match = re.match(r"^(\d{4})(?:[-/](\d{1,2})(?:[-/](\d{1,2}))?)?", value)
    if not match:
        return ""
    parts = match.groups()
    try:
        return date_parts({"page": {"date-parts": [[int(part) for part in parts if part]]}}, "page")
    except ValueError:
        return ""


def same_author(left, right):
    def parts(name):
        family, separator, given = name.partition(",")
        return canonical(f"{given} {family}" if separator else name).split()

    left_parts, right_parts = parts(left), parts(right)
    if not left_parts or not right_parts or left_parts[-1] != right_parts[-1]:
        return False
    if len(left_parts) == 1 or len(right_parts) == 1:
        return len(left_parts) == len(right_parts)
    a, b = left_parts[0], right_parts[0]
    return a == b or (min(len(a), len(b)) == 1 and a[0] == b[0])


def verify(http, candidate):
    requested_doi = candidate.doi
    known_url, known_pdf = CASES.get(requested_doi, ("", ""))
    if requested_doi:
        paper, pdfs = crossref_paper(http, requested_doi)
        if paper.kind == "other":
            raise SourceError("Work type is outside research scope")
        if not (paper.title and paper.authors and paper.publication_date):
            raise SourceError("Crossref bibliographic fields are incomplete")
        if requested_doi.startswith("10.3386/"):
            known_url = known_url or f"https://www.nber.org/papers/{requested_doi.split('/', 1)[1]}"
    else:
        paper, pdfs = None, []
    url = known_url or (candidate.url if series_identity(candidate.url) else "")
    url = url or (paper.official_url if paper else "")
    if not url:
        raise SourceError("No official landing page")
    data, official = http.read(url)
    host = urlsplit(official).hostname
    if host in CATALOG_HOSTS:
        raise SourceError("DOI did not resolve to a publisher")
    published_id = series_identity(official)
    official = public_reference(official)
    page = CitationPage(data)
    title = page.first("citation_title", "dc.title", "og:title")
    authors = page.values("citation_author", "dc.creator")
    published = page_date(page)
    journal = page.first("citation_journal_title")
    published_doi = normalize_doi(page.first("citation_doi", "dc.identifier"))
    abstract = plain(page.first("citation_abstract", "dc.description", "description", "og:description"))
    if paper is None and published_doi:
        paper, pdfs = crossref_paper(http, published_doi)
    if not title:
        raise SourceError("Official page lacks citable title")
    if paper is None:
        if not (published_id and len(authors) and published):
            raise SourceError("Publisher citation data incomplete without DOI")
        paper = Paper(title, authors, published, journal, "", official, "", "working_paper")
    else:
        if paper.kind == "other":
            raise SourceError("Work type is outside research scope")
        if canonical(title) != canonical(paper.title):
            raise SourceError("Crossref and publisher titles differ")
        if authors and (len(authors) > len(paper.authors) or not all(
            same_author(crossref_author, publisher_author)
            for crossref_author, publisher_author in zip(paper.authors, authors)
        )):
            raise SourceError("Crossref and publisher authors differ")
        if published_doi and published_doi != paper.doi:
            raise SourceError("Crossref and publisher DOIs differ")
        if published and published[:4] != paper.publication_date[:4]:
            # Online-first and issue dates can legitimately be in different years.
            raise SourceError("Publisher date differs from the Crossref publication year")
        if journal and paper.journal and canonical(journal) != canonical(paper.journal):
            raise SourceError("Crossref and publisher journal names differ")
    if paper.kind == "journal_article" and not (paper.doi and (paper.journal or journal)):
        raise SourceError("Journal article lacks DOI or venue")
    paper.official_url = official
    paper.publisher_id = published_id
    paper.journal = paper.journal or journal
    paper.abstract = paper.abstract or abstract
    paper.citations = candidate.citations
    paper.evidence.append(official)
    if published_id.startswith("IZA:"):
        pdfs.append(f"https://docs.iza.org/dp{published_id.split(':')[1]}.pdf")
    links = [known_pdf, *page.values("citation_pdf_url"), *pdfs]
    links.extend(link for link in page.links if urlsplit(link).path.casefold().endswith(".pdf"))
    approved_hosts = {host} | ({f"www.{host}"} if host and not host.startswith("www.") else set())
    if host:
        approved_hosts.add(host.removeprefix("www."))
    if published_id.startswith("IZA:"):
        approved_hosts |= {"docs.iza.org", "ftp.iza.org"}
    for link in links:
        target = urljoin(official, link) if link else ""
        if target and urlsplit(target).hostname in approved_hosts:
            try:
                check_url(target, http.hosts)
                paper.pdf_url = public_reference(target)
            except SourceError:
                continue
            break
    return paper
