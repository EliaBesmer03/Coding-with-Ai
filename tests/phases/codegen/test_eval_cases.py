from pathlib import Path

import pytest

from aise.phases.codegen.checks import check_generation_design
from aise.phases.design import check

from .eval.cases import CASES, EvalCase, selected_cases


def test_codegen_eval_cases_reuse_the_three_clean_stored_designs() -> None:
    assert [case.name for case in CASES] == ["todo-cli", "library-web", "group-chat"]

    for case in CASES:
        design = case.load_design()

        assert case.design_fixture.is_file()
        assert check(design, case.requirements) == []
        assert check_generation_design(design) == []


def test_group_chat_design_owns_its_external_translation_boundary() -> None:
    design = next(case for case in CASES if case.name == "group-chat").load_design()
    port = next(item for item in design.classes if item.name == "TranslationPort")
    service = next(item for item in design.classes if item.name == "TranslationService")
    application = next(item for item in design.components if item.name == "ChatApplication")

    assert port.stereotype == "interface"
    assert next(item for item in service.attributes if item.name == "api").type == "TranslationPort"
    assert "TranslationPort" in application.classes
    assert any(
        item.kind == "dependency"
        and item.source == "TranslationPort"
        and item.target == "TranslationApi"
        for item in design.relations
    )
    assert any(
        step.kind == "call"
        and step.source == "TranslationService"
        and step.target == "TranslationPort"
        for sequence in design.sequences
        for step in sequence.steps
    )
    assert not any(
        step.kind == "call"
        and step.source == "TranslationService"
        and step.target == "TranslationApi"
        for sequence in design.sequences
        for step in sequence.steps
    )


def test_selected_cases_defaults_to_every_case_in_canonical_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AISE_EVAL_CASES", raising=False)

    assert selected_cases() == CASES


def test_selected_cases_filters_one_or_more_names_without_reordering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AISE_EVAL_CASES", " group-chat, todo-cli ")

    assert [case.name for case in selected_cases()] == ["todo-cli", "group-chat"]


def test_selected_cases_rejects_unknown_names_clearly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AISE_EVAL_CASES", "todo-cli,missing")

    with pytest.raises(
        ValueError,
        match=(
            r"unknown AISE_EVAL_CASES: missing; available cases: "
            r"todo-cli, library-web, group-chat"
        ),
    ):
        selected_cases()


def test_missing_stored_design_fails_instead_of_generating_one(tmp_path: Path) -> None:
    case = EvalCase(source=CASES[0].source, design_fixture=tmp_path / "missing.json")

    with pytest.raises(FileNotFoundError, match="stored P2 design is missing for todo-cli"):
        case.load_design()
