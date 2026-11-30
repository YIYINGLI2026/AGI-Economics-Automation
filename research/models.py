"""Bibliographic records and conservative selection rules."""

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from html import unescape

TOPICS = {
    "AGI, AI and Agentic AI Economics": r"\beconom\w*\b|macroeconom|market structure|firm behavior",
    "Production Functions and General Equilibrium": r"production function|general equilibrium|production technolog|factor demand",
    "Labour Displacement and Complementarity": r"(?:labou?r|worker|job) displacement|complementarit|task automation|labou?r substitution",
    "Wages, Employment and Working Hours": r"\bwage|employment|working hours|labou?r market",
    "Income and Wealth Distribution": r"inequality|income distribution|wealth distribution",
    "Capital and AI Ownership": r"capital ownership|ai ownership|capital share|capital accumulation",
    "Economic Growth and Productivity": r"economic growth|productivity|macroeconom",
    "Taxation, Redistribution and UBI": r"taxation|redistribution|basic income|\bubi\b|social welfare|welfare effects",
    "Economic Institutions": r"economic institution|institutional economics|property rights|competition policy|market regulation",
    "Leisure and Tourism Demand": r"leisure|tourism demand|travel demand",
}
AI = r"artificial intelligence|\bai\b|\bagi\b|\baai\b|large language model|agentic ai|machine learning"
OPINION = r"^(editorial|foreword|commentary|comment on|book review|letter to the editor|news|speech|remarks|policy commentary|keynote)\b"
RESEARCH = r"\b(model\w*|estimat\w*|evidence|experiment\w*|theor\w*|data|survey\w*|empiric\w*|analy[sz]\w*)\b"
TECHNICAL = r"\b(clinical|patient|cancer|diagnos\w*|imaging|segmentation|detection|microgrid|robot navigation|benchmark\w*|fault prediction)\b"
ECON_JOURNALS = {
    "american economic review", "the american economic review", "aer insights",
    "the quarterly journal of economics", "quarterly journal of economics",
    "econometrica", "journal of political economy", "the review of economic studies",
    "review of economic studies", "the review of economics and statistics",
    "review of economics and statistics", "journal of labor economics",
    "journal of economic growth", "journal of monetary economics", "labour economics",
    "journal of public economics", "journal of development economics", "economic journal",
    "the economic journal", "economics letters", "economic modelling", "research policy",
    "journal of economic dynamics and control", "international tax and public finance",
    "journal of applied econometrics", "applied economics",
    "the singapore economic review", "singapore economic review", "local economy",
}


def plain(value: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", value)).split())


def canonical(value: str) -> str:
    folded = unicodedata.normalize("NFKD", plain(value).casefold())
    letters = "".join(char for char in folded if not unicodedata.combining(char))
    return " ".join(re.findall(r"[^\W_]+", letters))


def normalize_doi(value: str) -> str:
    value = re.sub(r"^(https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip(), flags=re.I)
    return value.casefold() if re.fullmatch(r"10\.\d{4,9}/[^\s]+", value) else ""


def date_parts(record: dict, *keys: str) -> str:
    for key in keys:
        parts = (record.get(key) or {}).get("date-parts") or [[]]
        try:
            year, month, day = (parts[0] + [1, 1])[:3]
            value = date(year, month, day).isoformat()
        except (TypeError, ValueError):
            continue
        return value[:{1: 4, 2: 7, 3: 10}[min(3, len(parts[0]))]]
    return ""


def topics_for(title: str, abstract: str) -> list[str]:
    text = canonical(f"{title} {abstract}")
    if not re.search(AI, text):
        return []
    return [topic for topic, pattern in TOPICS.items() if re.search(pattern, text)]


def economics_venue(venue: str) -> bool:
    name = canonical(venue)
    return name in ECON_JOURNALS or name.startswith("american economic journal ")


def economics_relevant(title: str, abstract: str) -> bool:
    topics = topics_for(title, abstract)
    if not topics:
        return False
    if re.search(TECHNICAL, canonical(title)):
        return bool(topics_for(title, "") and re.search(
            r"\bwages?\b|employment|labou?r market|economic welfare|economic growth|income distribution",
            canonical(title),
        ))
    return True


@dataclass
class Paper:
    title: str
    authors: list[str]
    publication_date: str
    journal: str
    doi: str
    official_url: str
    pdf_url: str
    kind: str
    abstract: str = ""
    related_dois: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    publisher_id: str = ""
    citations: int | None = None
    series: str = ""
    access_issue: str = ""
    pdf_options: tuple[str, ...] = ()

    def research_eligible(self) -> bool:
        return bool(
            self.authors and economics_relevant(self.title, self.abstract)
            and not re.search(OPINION, canonical(self.title))
            and re.search(RESEARCH, canonical(self.abstract))
        )

    def reputable_source(self) -> bool:
        return economics_venue(self.journal) or self.publisher_id.startswith(
            ("NBER:", "CEPR:", "IZA:", "FED:", "NYFED:", "MIT:")
        )

    def rank(self, today: date) -> int | None:
        if self.kind not in {"journal_article", "working_paper", "preprint"}:
            return None
        if not self.research_eligible() or not self.reputable_source():
            return None
        try:
            parts = self.publication_date.split("-")
            earliest = date.fromisoformat("-".join((parts + ["01", "01"])[:3]))
        except ValueError:
            return None
        age = (today - earliest).days
        if 0 <= age <= 7:
            return 0
        if 0 <= age <= 30:
            return 1
        if discovery_start(today) <= earliest <= today:
            return 2
        return None

    def index_entry(self, retrieval_date: date) -> dict:
        entry = asdict(self)
        del entry["abstract"]
        del entry["access_issue"]
        del entry["pdf_options"]
        entry["research_topics"] = topics_for(self.title, self.abstract)
        entry["retrieval_date"] = retrieval_date.isoformat()
        return entry


def discovery_start(today: date) -> date:
    try:
        return today.replace(year=today.year - 3)
    except ValueError:
        return today.replace(year=today.year - 3, day=28)


RECENT_WINDOWS = (timedelta(days=7), timedelta(days=30))
