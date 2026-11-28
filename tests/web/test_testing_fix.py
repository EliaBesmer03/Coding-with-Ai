"""The one-click test correction is built from the diagnoses that blame the tests."""

from aise.phases.testing.models import FailureDiagnosis, FixRecommendation
from aise.web.testing import suite_correction


def diagnosis(owner: str, action: str, *, nodeids: list[str] | None = None) -> FailureDiagnosis:
    recommendation = {
        "owner": owner,
        "summary": f"{owner} summary",
        "evidence": ["failed: TypeError"],
        "action": action,
    }
    if owner == "code":
        recommendation["code_request"] = {
            "diagnosis_ids": ["DIA-9"],
            "source_sha256": "a" * 64,
            "instruction": "fix it",
            "evidence": ["failed: TypeError"],
        }
    return FailureDiagnosis(
        id="DIA-1" if owner == "tests" else "DIA-9",
        nodeids=nodeids or ["tests/unit/test_a.py::test_x"],
        classification="test_defect" if owner == "tests" else "product_defect",
        explanation="why",
        evidence=["failed: TypeError"],
        recommendation=FixRecommendation.model_validate(recommendation),
    )


def test_the_instruction_carries_each_test_defect_and_its_recommended_correction() -> None:
    text = suite_correction(
        [diagnosis("tests", "Pass a temporary path to HabitRepository in the helper.")]
    )

    assert text is not None
    assert "DIA-1" in text and "tests/unit/test_a.py::test_x" in text
    assert "Pass a temporary path to HabitRepository" in text
    assert "never weaken" in text


def test_code_defects_are_not_test_fixes() -> None:
    assert suite_correction([]) is None
    assert suite_correction([diagnosis("code", "Change the product.")]) is None
