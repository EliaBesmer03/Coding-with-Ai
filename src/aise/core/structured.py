"""Turning a model's free-text answer into a validated Pydantic instance."""

import json
import re

from pydantic import BaseModel

FENCED_BLOCK = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def schema_instruction(output: type[BaseModel]) -> str:
    schema = json.dumps(output.model_json_schema(), indent=2)
    return (
        "Respond with a single JSON object that matches this JSON schema. "
        f"Output only the JSON, no explanations.\n\n{schema}"
    )


def repair_instruction(errors: str) -> str:
    return (
        "Your answer could not be parsed into the required JSON schema:\n"
        f"{errors}\n\nReply again with only the corrected JSON object."
    )


def extract_json(text: str) -> str:
    """Strip Markdown fences or surrounding prose some models add around the JSON."""
    fenced = FENCED_BLOCK.search(text)
    if fenced:
        return fenced.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        return text[start : end + 1]
    return text.strip()
