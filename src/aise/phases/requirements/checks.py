"""Deterministic quality rules for requirements (English and German). Pure functions."""

import re

from aise.phases.requirements.models import Finding
from aise.store.requirements import Requirement, RequirementsDoc

VAGUE_TERMS = {
    # English
    "fast", "quick", "quickly", "easy", "easily", "user-friendly", "user friendly", "intuitive",
    "simple", "efficient", "efficiently", "secure", "scalable", "robust", "flexible", "modern",
    "reliable", "responsive", "nice", "good",
    # German
    "schnell", "einfach", "benutzerfreundlich", "intuitiv", "effizient", "sicher", "skalierbar",
    "flexibel", "zuverlässig", "performant", "angenehm",  # "modern", "robust": same as EN
}  # fmt: skip
UNTESTABLE = [
    r"\bworks? (correctly|properly|as expected)\b",
    r"\bis (handled|supported) (correctly|properly)?\b",
    r"\b(are|is) handled\b",
    r"\bfunktionier\w*\b",
    r"\bwie erwartet\b",
    r"\bkorrekt (behandelt|funktioniert)\b",
]
_MEASURE = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:ms|s|sec\w*|min\w*|h|hours?|%|kb|mb|gb|users?|requests?|tasks?"
    r"|clicks?|sekunden?|minuten?|stunden?|nutzer\w*|anfragen|aufgaben|klicks?)\b"
    r"|\b(?:less than|more than|under|over|at most|at least|within|up to|weniger als|mehr als"
    r"|höchstens|mindestens|innerhalb|unter|bis zu)\s+\d",
    re.IGNORECASE,
)
_SENTENCES = re.compile(r"[^.;!?\n]+")


def check(doc: RequirementsDoc, sources: str) -> list[Finding]:
    """`sources` = the description plus the developer's answers (for quote checks)."""
    findings: list[Finding] = []
    seen_titles: dict[str, str] = {}
    normalised_sources = _normalise(sources)
    for req in doc.requirements:
        findings += _vague(req)
        if req.type == "functional" and not req.acceptance:
            findings.append(
                Finding(
                    rule="missing-acceptance",
                    requirement_id=req.id,
                    message=f"{req.id} has no acceptance criteria",
                    severity="error",
                )
            )
        for criterion in req.acceptance:
            if any(re.search(p, criterion, re.IGNORECASE) for p in UNTESTABLE):
                findings.append(
                    Finding(
                        rule="untestable-acceptance",
                        requirement_id=req.id,
                        message=f"'{criterion}' has no observable outcome",
                    )
                )
        if req.source and _normalise(req.source) not in normalised_sources:
            findings.append(
                Finding(
                    rule="unknown-source",
                    requirement_id=req.id,
                    message=f"source quote '{req.source}' is not in the description or answers",
                    severity="error",
                )
            )
        title = re.sub(r"[^\w]+", " ", req.title.lower()).strip()
        if title in seen_titles:
            findings.append(
                Finding(
                    rule="duplicate",
                    requirement_id=req.id,
                    message=f"{req.id} has the same title as {seen_titles[title]}",
                )
            )
        seen_titles.setdefault(title, req.id)
    return findings


def _vague(req: Requirement) -> list[Finding]:
    texts = [req.title, req.description, *req.acceptance]
    words: list[str] = []
    for text in texts:
        for sentence in _SENTENCES.findall(text):
            if _MEASURE.search(sentence):
                continue
            words += [
                term
                for term in VAGUE_TERMS
                if re.search(rf"(?<![\w-]){re.escape(term)}(?![\w-])", sentence, re.IGNORECASE)
            ]
    if not words:
        return []
    terms = ", ".join(sorted(set(words)))
    return [
        Finding(
            rule="vague-term",
            requirement_id=req.id,
            message=f"{req.id} uses '{terms}' without a measurable criterion",
        )
    ]


def _normalise(text: str) -> str:
    return " ".join(text.lower().strip().strip("\"'“”„").split())
