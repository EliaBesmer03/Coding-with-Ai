"""Durable Markdown evidence for the P5 live evaluation."""

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .cases import EvalCase

REPORTS = Path(__file__).parents[4] / "docs" / "eval"


@dataclass(frozen=True)
class Coverage:
    covered: int = 0
    total: int = 0

    @property
    def complete(self) -> bool:
        return self.total > 0 and self.covered == self.total

    def label(self) -> str:
        if self.total == 0:
            return "0/0 (n/a)"
        return f"{self.covered}/{self.total} ({self.covered / self.total:.0%})"


@dataclass
class EvalResult:
    case: EvalCase
    stage: str = "setup"
    files: list[str] = field(default_factory=list)
    scenarios: int = 0
    requirement_traces: Coverage = Coverage()
    use_case_traces: Coverage = Coverage()
    line_coverage: float | None = None
    branch_coverage: float | None = None
    selected_runs: int = 0
    full_runs: int = 0
    final_full_run_id: str | None = None
    mutation_outcomes: list[str] = field(default_factory=list)
    defect_proof: bool = False
    findings: list[str] = field(default_factory=list)
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0
    error: str | None = None

    @property
    def complete(self) -> bool:
        return self.stage == "complete" and self.error is None


def write_report(
    results: list[EvalResult],
    models: Counter[str],
    partial: bool,
    *,
    reports: Path = REPORTS,
    today: date | None = None,
) -> Path:
    """Write evidence before assertions so failed and partial runs remain auditable."""
    report_date = today or date.today()
    main_model = models.most_common(1)[0][0] if models else "unknown"
    safe_model = re.sub(r"[^A-Za-z0-9._-]+", "-", main_model).strip("-._") or "unknown"
    suffix = "-partial-" + "-".join(result.case.name for result in results) if partial else ""
    path = reports / f"testing-{report_date.isoformat()}-{safe_model}{suffix}.md"
    reports.mkdir(parents=True, exist_ok=True)

    lines = [
        f"# P5 eval: testing ({report_date.isoformat()})",
        "",
        "Models used (answers per model): "
        + (
            ", ".join(f"{_line(model)} x{count}" for model, count in models.most_common()) or "none"
        ),
        "",
        "Inputs are the stored, approved P2 designs and committed P4 source fixtures. No "
        "requirements, design or code-generation agent is run by this evaluation.",
        "",
        "| Case | Stage | Files | Scenarios | Requirement traces | Use-case traces | Line | "
        "Branch | Selected/full runs | Final full | Mutations | Defect proof | Findings | Calls | "
        "Tokens (in + out) | Seconds |",
        "|---|---|---:|---:|---|---|---:|---:|---:|---|---:|---|---:|---:|---:|---:|",
    ]
    for result in results:
        lines.append(
            f"| {_cell(result.case.name)} | {_cell(result.stage)} | {len(result.files)} | "
            f"{result.scenarios} | {result.requirement_traces.label()} | "
            f"{result.use_case_traces.label()} | {_rate(result.line_coverage)} | "
            f"{_rate(result.branch_coverage)} | {result.selected_runs}/{result.full_runs} | "
            f"{_cell(result.final_full_run_id or 'none')} | "
            f"{_cell(', '.join(result.mutation_outcomes) or 'none')} | "
            f"{'yes' if result.defect_proof else 'no'} | {len(result.findings)} | "
            f"{result.calls} | {result.prompt_tokens:,} + {result.completion_tokens:,} | "
            f"{result.seconds:.1f} |"
        )

    lines += ["", "## Details", ""]
    for result in results:
        lines += [f"### {_line(result.case.name)}", "", f"- stage: {_line(result.stage)}"]
        if result.error is not None:
            lines.append(f"- failure: {_line(result.error)}")
        lines += [
            f"- model calls: {result.calls}",
            f"- tokens: {result.prompt_tokens:,} + {result.completion_tokens:,}",
            f"- duration: {result.seconds:.1f} seconds",
            f"- scenarios: {result.scenarios}",
            f"- requirement traces: {result.requirement_traces.label()}",
            f"- use-case traces: {result.use_case_traces.label()}",
            f"- line/branch coverage: {_rate(result.line_coverage)} / "
            f"{_rate(result.branch_coverage)}",
            f"- selected/full runs: {result.selected_runs}/{result.full_runs}; final full: "
            f"{_line(result.final_full_run_id or 'none')}",
            f"- mutation outcomes: {_line(', '.join(result.mutation_outcomes) or 'none')}",
            f"- controlled defect proof: {'yes' if result.defect_proof else 'no'}",
            "- test files:",
            *([f"  - `{_code(item)}`" for item in result.files] or ["  - none"]),
            "- findings:",
            *([f"  - {_line(item)}" for item in result.findings] or ["  - none"]),
            "",
        ]
    path.write_text("\n".join(lines).rstrip() + "\n")
    return path


def _line(value: object) -> str:
    return " ".join(str(value).split())


def _cell(value: object) -> str:
    return _line(value).replace("|", "\\|")


def _code(value: object) -> str:
    return _line(value).replace("`", "\\`")


def _rate(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"
