"""Durable Markdown evidence for the P4 live evaluation."""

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
    dependencies: list[str] = field(default_factory=list)
    class_alignment: Coverage = Coverage()
    requirement_traces: Coverage = Coverage()
    use_case_traces: Coverage = Coverage()
    class_traces: Coverage = Coverage()
    error_findings: list[str] = field(default_factory=list)
    warning_findings: list[str] = field(default_factory=list)
    calls: int = 0
    design_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0
    error: str | None = None


def write_report(
    results: list[EvalResult],
    models: Counter[str],
    partial: bool,
    *,
    reports: Path = REPORTS,
    today: date | None = None,
) -> Path:
    """Write all available evidence, including partial and failed case data."""
    report_date = today or date.today()
    main_model = models.most_common(1)[0][0] if models else "unknown"
    safe_model = re.sub(r"[^A-Za-z0-9._-]+", "-", main_model).strip("-._") or "unknown"
    suffix = "-partial-" + "-".join(result.case.name for result in results) if partial else ""
    path = reports / f"codegen-{report_date.isoformat()}-{safe_model}{suffix}.md"
    reports.mkdir(parents=True, exist_ok=True)

    lines = [
        f"# P4 eval: code generation ({report_date.isoformat()})",
        "",
        "Models used (answers per model): "
        + (
            ", ".join(f"{_line(model)} x{count}" for model, count in models.most_common()) or "none"
        ),
        "",
        "Generated code was inspected statically and was not executed.",
        "",
        "| Case | Stage | Files | Dependencies | Class alignment | Requirement traces | "
        "Use-case traces | Class traces | Errors | Warnings | Calls | Tokens (in + out) "
        "| Seconds |",
        "|---|---|---:|---:|---|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for result in results:
        lines.append(
            f"| {_cell(result.case.name)} | {_cell(result.stage)} | {len(result.files)} | "
            f"{len(result.dependencies)} | {result.class_alignment.label()} | "
            f"{result.requirement_traces.label()} | {result.use_case_traces.label()} | "
            f"{result.class_traces.label()} | {len(result.error_findings)} | "
            f"{len(result.warning_findings)} | {result.calls} | "
            f"{result.prompt_tokens:,} + {result.completion_tokens:,} | {result.seconds:.1f} |"
        )

    lines += ["", "## Details", ""]
    for result in results:
        lines += [f"### {_line(result.case.name)}", "", f"- stage: {_line(result.stage)}"]
        if result.error is not None:
            lines.append(f"- failure: {_line(result.error)}")
        lines += [
            f"- model calls: {result.calls} (design-generation calls: {result.design_calls})",
            f"- tokens: {result.prompt_tokens:,} + {result.completion_tokens:,}",
            f"- duration: {result.seconds:.1f} seconds",
            f"- class alignment: {result.class_alignment.label()}",
            f"- functional requirement traces: {result.requirement_traces.label()}",
            f"- use-case traces: {result.use_case_traces.label()}",
            f"- class traces: {result.class_traces.label()}",
            "- files:",
            *([f"  - `{_code(item)}`" for item in result.files] or ["  - none"]),
            "- dependencies:",
            *([f"  - `{_code(item)}`" for item in result.dependencies] or ["  - none"]),
            "- error findings:",
            *([f"  - {_line(item)}" for item in result.error_findings] or ["  - none"]),
            "- warning findings:",
            *([f"  - {_line(item)}" for item in result.warning_findings] or ["  - none"]),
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
