"""Public scholarly search and publisher metadata verification."""

import json
import re
import time
from dataclasses import dataclass, field
from http.client import HTTPException
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .models import Paper, canonical, date_parts, economics_venue, normalize_doi, plain

CROSSREF = "https://api.crossref.org/works"
OPENALEX = "https://api.openalex.org/works"
DATACITE = "https://api.datacite.org/dois"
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
    "federalreserve.gov": ("FED", r"/econres/feds/([^/]+)\.htm$"),
    "newyorkfed.org": ("NYFED", r"/research/staff_reports/(sr\d+)(?:\.html|/|$)"),
    "econstor.eu": ("ECONSTOR", r"/handle/10419/(\d+)(?:/|$)"),
    "economics.mit.edu": ("MIT", r"/research/working-papers/([^/]+)(?:/|$)"),
}
SERIES_LISTS = (
    "https://cepr.org/publications/discussion-papers",
    "https://www.iza.org/publications/dps",
)
OPEN_REPOSITORIES = {
    "econstor.eu", "zenodo.org", "osf.io", "dash.harvard.edu", "ora.ox.ac.uk",
    "repository.cam.ac.uk", "economics.mit.edu", "openknowledge.worldbank.org",
    "nber.org", "cepr.org", "iza.org", "docs.iza.org", "ftp.iza.org",
    "federalreserve.gov", "newyorkfed.org",
}
DEFAULT_HOSTS = {
    "api.crossref.org", "api.openalex.org", "api.datacite.org", "doi.org",
    "www.nber.org", "nber.org", "cepr.org", "www.cepr.org",
    "www.iza.org", "iza.org", "docs.iza.org", "ftp.iza.org",
    "www.aeaweb.org", "academic.oup.com", "www.cambridge.org",
    "www.sciencedirect.com", "link.springer.com", "www.nature.com",
    "onlinelibrary.wiley.com", "www.tandfonline.com", "www.journals.uchicago.edu",
    "direct.mit.edu", "journals.uchicago.edu", "www.federalreserve.gov",
    "www.newyorkfed.org", "www.econstor.eu", "econstor.eu", "zenodo.org",
    "osf.io",
    "bristoluniversitypressdigital.com", "journals.sagepub.com", "www.worldscientific.com",
} | OPEN_REPOSITORIES | {"www.repository.cam.ac.uk"}
CATALOG_HOSTS = {"api.crossref.org", "api.openalex.org", "api.datacite.org", "doi.org", "dx.doi.org"}
SERIES_NAMES = {
    "NBER": "NBER Working Paper Series", "CEPR": "CEPR Discussion Papers",
    "IZA": "IZA Discussion Papers", "FED": "Finance and Economics Discussion Series",
    "NYFED": "Federal Reserve Bank of New York Staff Reports",
    "MIT": "MIT Economics Working Papers",
}


class SourceError(Exception):
    pass


class NetworkError(SourceError):
    """Connectivity, HTTP rejection or policy denial."""


class NotFound(SourceError):
    """A successful connection returned HTTP 404 for this specific resource."""


class AcademicError(SourceError):
    """Verified metadata is incomplete, conflicting or out of scope."""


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
        self.crossref_ready_at = 0.0

    def open(self, url):
        host = check_url(url, self.hosts)
        if host in self.unavailable:
            raise NetworkError(f"{host}: unavailable earlier in this run")
        for attempt in range(2):
            if host == "api.crossref.org":
                delay = self.crossref_ready_at - time.monotonic()
                if delay > 10:
                    raise NetworkError(f"{host}: Retry-After still active")
                if delay > 0:
                    time.sleep(delay)
                self.crossref_ready_at = time.monotonic() + 0.5
            try:
                return self.opener.open(
                    Request(url, headers={"User-Agent": "AGI-Economics-Automation/0.1"}), timeout=20
                )
            except HTTPError as error:
                error.close()
                if error.code == 404:
                    raise NotFound(f"{host}: HTTP 404") from None
                if error.code == 429 and host == "api.crossref.org":
                    retry_after = error.headers.get("Retry-After", "") if error.headers else ""
                    delay = max(1, int(retry_after)) if retry_after.isdecimal() else 3
                    self.crossref_ready_at = time.monotonic() + delay
                    if attempt == 0 and delay <= 10:
                        continue
                elif error.code == 429:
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
        except (OSError, HTTPException):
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
    citations: int | None = None
    title: str = ""
    abstract: str = ""
    venue: str = ""
    pdf_urls: tuple[str, ...] = ()
    crossref_record: dict | None = field(default=None, repr=False)

    @property
    def key(self):
        return self.doi or series_identity(self.url) or public_reference(self.url)

    def preferred_source(self):
        return bool(series_identity(self.url)) or economics_venue(self.venue)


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
    return [Candidate(doi, crossref_landing(record), title=next(iter(record.get("title") or []), ""),
                      abstract=plain(record.get("abstract") or ""),
                      venue=next(iter(record.get("container-title") or []), ""),
                      crossref_record=record)
            for record in records if (doi := normalize_doi(record.get("DOI", "")))]


def openalex_search(http, topic, start, end, api_key, *, important=False):
    params = {
        "search": topic,
        "filter": f"from_publication_date:{start},to_publication_date:{end}",
        "per-page": 8,
    }
    if api_key:
        params["api_key"] = api_key
    if important:
        params["sort"] = "cited_by_count:desc"
    records = http.json(f"{OPENALEX}?{urlencode(params)}")["results"]
    candidates = []
    for record in records:
        doi = normalize_doi(record.get("doi") or "")
        primary = record.get("primary_location") or {}
        locations = [primary, *(record.get("locations") or [])]
        location = next((item["landing_page_url"] for item in locations
                         if series_identity(item.get("landing_page_url") or "")), "")
        landing = location or primary.get("landing_page_url") or ""
        if doi or location:
            tokens = record.get("abstract_inverted_index") or {}
            abstract = " ".join(word for _, word in sorted(
                (position, word) for word, positions in tokens.items() for position in positions
            ))
            venue = (primary.get("source") or {}).get("display_name") or ""
            candidates.append(Candidate(doi, landing, record.get("cited_by_count"),
                                        record.get("display_name") or "", abstract, venue,
                                        tuple(item["pdf_url"] for item in locations
                                              if item.get("pdf_url") and item.get("is_oa"))))
    return candidates


def publisher_list(http, url):
    data, effective = http.read(url)
    links = dict.fromkeys(urljoin(effective, link) for link in CitationPage(data).links)
    # The publisher landing page is verified individually before a PDF is selected.
    return [Candidate(url=link) for link in links if series_identity(link)][:20]


def is_landing(url):
    parsed = urlsplit(url or "")
    return parsed.scheme == "https" and parsed.hostname and parsed.hostname not in CATALOG_HOSTS


def crossref_landing(record):
    primary = ((record.get("resource") or {}).get("primary") or {}).get("URL")
    return next((url for url in (primary, record.get("URL")) if is_landing(url)), "")


def crossref_paper(http, doi, record=None):
    if record is None:
        record = http.json(f"{CROSSREF}/{quote(doi, safe='/')}")["message"]
    if normalize_doi(record.get("DOI", "")) != doi:
        raise AcademicError("Crossref returned a different DOI")
    title = plain(next(iter(record.get("title") or []), ""))
    authors = [" ".join(filter(None, (author.get("given"), author.get("family"))))
               for author in record.get("author") or []]
    authors = [author for author in authors if author]
    subtype = canonical(record.get("subtype") or "")
    if subtype in {"speech", "policy commentary", "editorial", "commentary"}:
        kind = "speech_or_commentary"
    elif doi.startswith("10.3386/w"):
        kind = "working_paper"
    elif record.get("type") == "journal-article":
        kind = "journal_article"
    elif record.get("type") == "posted-content":
        kind = "working_paper" if record.get("subtype") == "working-paper" else "preprint"
    else:
        kind = "other"
    dates = [date_parts(record, key) for key in ("published-online", "published-print")]
    published = min(filter(None, dates), default=date_parts(record, "published", "issued"))
    container = next(iter(record.get("container-title") or []), "")
    relationships = {"is-preprint-of", "has-preprint", "is-version-of", "has-version",
                     "is-manuscript-of", "is-identical-to"}
    related = sorted({normalized for name, records in (record.get("relation") or {}).items()
                      if name in relationships for item in records if item.get("id-type") == "doi"
                      if (normalized := normalize_doi(item.get("id", ""))) and normalized != doi})
    abstract = plain(record.get("abstract") or "")
    pdfs = [link["URL"] for link in record.get("link") or [] if link.get("URL")
            and link.get("content-type") == "application/pdf"
            and link.get("intended-application") != "text-mining"]
    return Paper(
        title, authors, published, container if kind == "journal_article" else "", doi,
        crossref_landing(record) or doi_url(doi), "", kind,
        abstract, related, [f"{CROSSREF}/{quote(doi, safe='/')}"],
        series=container if kind == "working_paper" else "",
    ), pdfs


def datacite_paper(http, doi):
    url = f"{DATACITE}/{quote(doi, safe='/')}"
    record = http.json(url)["data"]["attributes"]
    if normalize_doi(record.get("doi") or "") != doi:
        raise AcademicError("DataCite returned a different DOI")
    title = plain(next((item["title"] for item in record.get("titles") or []
                        if item.get("title") and not item.get("titleType")), ""))
    authors = [creator.get("name") or " ".join(filter(None, (creator.get("givenName"),
               creator.get("familyName")))) for creator in record.get("creators") or []]
    dates = [item.get("date") or "" for item in record.get("dates") or []
             if item.get("dateType") in {"Issued", "Published"}]
    published = next((value for value in dates if re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?)?", value)),
                     str(record.get("publicationYear") or ""))
    types = record.get("types") or {}
    resource_type = canonical(types.get("resourceType") or "")
    general = types.get("resourceTypeGeneral")
    kind = {"JournalArticle": "journal_article", "Preprint": "preprint"}.get(general, "other")
    if "working paper" in resource_type or "discussion paper" in resource_type:
        kind = "working_paper"
    elif "preprint" in resource_type:
        kind = "preprint"
    container = record.get("container") or {}
    venue = container.get("title") or ""
    relation_types = {"IsPreprintOf", "HasPreprint", "IsVersionOf", "HasVersion", "IsIdenticalTo"}
    related = sorted({value for item in record.get("relatedIdentifiers") or []
                      if item.get("relationType") in relation_types
                      and (value := normalize_doi(item.get("relatedIdentifier") or "")) and value != doi})
    abstract = plain(next((item.get("description") or "" for item in record.get("descriptions") or []
                           if item.get("descriptionType") == "Abstract"), ""))
    return Paper(title, [author for author in authors if author], published,
                 venue if kind == "journal_article" else "", doi, record.get("url") or doi_url(doi),
                 "", kind, abstract, related, [url], series=venue if kind == "working_paper" else ""), (
        record.get("contentUrl") or []
    )


def registered_paper(http, doi, crossref_record=None):
    try:
        return crossref_paper(http, doi, crossref_record)
    except NotFound:
        return datacite_paper(http, doi)


def page_date(page):
    value = page.first("citation_publication_date", "citation_date", "dc.date",
                       "dc.date.issued", "dcterms.issued")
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


def publisher_hosts(url):
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    hosts = {host, f"www.{host}"} if host else set()
    if host == "iza.org":
        hosts.update(("docs.iza.org", "ftp.iza.org"))
    return hosts


def publisher_paper(page, official, doi, publisher_id):
    label = publisher_id.split(":")[0]
    series = SERIES_NAMES.get(label, "")
    kind = "working_paper" if series else "other"
    if label == "ECONSTOR":
        type_value = canonical(page.first("dc.type", "dcterms.type", "citation_article_type"))
        if "working paper" in type_value or "discussion paper" in type_value:
            kind = "working_paper"
            series = page.first("citation_series_title", "dc.relation.ispartofseries")
    return Paper(
        page.first("citation_title", "dc.title", "dcterms.title", "og:title"),
        page.values("citation_author", "dc.creator", "dcterms.creator"),
        page_date(page), page.first("citation_journal_title") if kind == "other" else "",
        doi, official, "", kind,
        plain(page.first("citation_abstract", "dc.description", "dcterms.abstract",
                         "description", "og:description")),
        evidence=[official], publisher_id=publisher_id, series=series,
    )


def merge_publisher(paper, original):
    if original.title and canonical(original.title) != canonical(paper.title):
        raise AcademicError("Registry and publisher titles differ")
    if original.authors and (len(original.authors) > len(paper.authors) or not all(
        same_author(registered, page_author)
        for registered, page_author in zip(paper.authors, original.authors)
    )):
        raise AcademicError("Registry and publisher authors differ")
    if original.publication_date and original.publication_date[:4] != paper.publication_date[:4]:
        raise AcademicError("Registry and publisher publication years differ")
    if original.journal and paper.journal and canonical(original.journal) != canonical(paper.journal):
        raise AcademicError("Registry and publisher journal names differ")
    paper.journal = paper.journal or original.journal
    if original.kind == "working_paper" and not paper.journal:
        paper.kind = original.kind
        paper.series = original.series or paper.series
        if len(original.publication_date) >= len(paper.publication_date):
            paper.publication_date = original.publication_date
    paper.publisher_id = original.publisher_id
    paper.official_url = original.official_url
    paper.abstract = paper.abstract or original.abstract
    paper.evidence.extend(original.evidence)


def verify(http, candidate):
    doi = candidate.doi
    known_url, known_pdf = CASES.get(doi, ("", ""))
    if not known_url and re.fullmatch(r"10\.3386/w\d+", doi):
        identifier = doi.split("/", 1)[1]
        known_url = f"https://www.nber.org/papers/{identifier}"
        known_pdf = f"https://www.nber.org/system/files/working_papers/{identifier}/{identifier}.pdf"
    paper, pdfs, problems = None, [], []
    if doi:
        try:
            paper, pdfs = registered_paper(http, doi, candidate.crossref_record)
        except (NetworkError, NotFound) as error:
            problems.append(error)
        if paper and not (paper.title and paper.authors and paper.publication_date):
            paper, pdfs = None, []
            problems.append(AcademicError("DOI registry bibliographic fields are incomplete"))

    locations = dict.fromkeys(url for url in (
        known_url, candidate.url if series_identity(candidate.url) else "",
        paper.official_url if paper else "", candidate.url,
    ) if is_landing(url))
    for url in locations:
        try:
            data, effective = http.read(url)
        except (NetworkError, NotFound) as error:
            problems.append(error)
            continue
        if not is_landing(effective):
            continue
        official = public_reference(effective)
        page = CitationPage(data)
        page_doi = normalize_doi(page.first("citation_doi", "dc.identifier"))
        if page_doi and doi and page_doi != doi:
            raise AcademicError("Registry and publisher DOIs differ")
        original = publisher_paper(page, official, doi or page_doi, series_identity(official))
        if paper is None:
            if original.kind == "working_paper" and original.title and original.authors and original.publication_date:
                paper = original
            elif page_doi and not doi:
                paper, pdfs = registered_paper(http, page_doi)
            else:
                continue
        if paper is not original:
            merge_publisher(paper, original)
        page_links = [*page.values("citation_pdf_url"), *page.values("dc.identifier")]
        page_links.extend(link for link in page.links if urlsplit(link).path.casefold().endswith(".pdf"))
        pdfs = [*page_links, *pdfs]
        break

    if paper is None:
        if error := next((problem for problem in problems if isinstance(problem, NetworkError)), None):
            raise error
        raise AcademicError("No complete DOI registry or verified institutional repository record")
    if paper.kind not in {"journal_article", "working_paper", "preprint"}:
        raise AcademicError("Work type is outside research scope")
    if paper.kind == "journal_article" and not (paper.doi and paper.journal):
        raise AcademicError("Journal article lacks DOI or journal")
    paper.citations = candidate.citations
    if not paper.abstract and canonical(candidate.title) == canonical(paper.title):
        paper.abstract = candidate.abstract
    if paper.publisher_id.startswith("IZA:"):
        pdfs.append(f"https://docs.iza.org/dp{paper.publisher_id.split(':')[1]}.pdf")
    if not is_landing(paper.official_url):
        paper.official_url = next((url for url in pdfs if is_landing(url)), paper.official_url)
    paper.official_url = public_reference(paper.official_url)
    approved = publisher_hosts(paper.official_url)
    alternatives = []
    for link in (known_pdf, *pdfs, *candidate.pdf_urls):
        target = urljoin(paper.official_url, link) if link else ""
        host = urlsplit(target).hostname or ""
        # A repository link comes from verified publisher metadata or OpenAlex's OA locations.
        if target and (host in approved or (
            host.removeprefix("www.") in OPEN_REPOSITORIES
        )):
            try:
                check_url(target, http.hosts)
                alternatives.append(public_reference(target))
            except NetworkError as error:
                problems.append(error)
    paper.pdf_options = tuple(dict.fromkeys(alternatives))
    paper.pdf_url = next(iter(paper.pdf_options), "")
    if not paper.pdf_url:
        network_problem = next((problem for problem in problems if isinstance(problem, NetworkError)), None)
        if network_problem:
            paper.access_issue = str(network_problem)
    return paper
