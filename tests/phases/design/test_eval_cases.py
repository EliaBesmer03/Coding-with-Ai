import pytest

from aise.phases.requirements import check as check_requirements
from aise.store.requirements import parse, render

from .eval.cases import CASES, Case


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_eval_requirements_are_valid_and_clean(case: Case) -> None:
    doc = case.requirements
    assert parse(render(doc), "requirements.md") == doc
    assert check_requirements(doc, case.description) == []
    assert any(r.type == "functional" for r in doc.requirements)
