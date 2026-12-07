"""Typed model answers without Pydantic.

The Vis Python runtime does not supply Pydantic, so `Session.run(response_model=...)`
cannot run in the extension worker. Each answer type here gives a JSON Schema and a
strict reader. `ask` sends the request with the schema, reads the final answer of the
turn and, when the answer is not valid, asks the same session again with the problem.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any, Protocol, TypeVar

# Corrections after the first answer, as `Session.run` does with `response_model`.
MOST_CORRECTIONS = 2


class Answer(Protocol):
    @classmethod
    def json_schema(cls) -> dict[str, Any]: ...

    @classmethod
    def from_json(cls, data: Any) -> Answer: ...


A = TypeVar("A", bound=Answer)


class AnswerError(ValueError):
    """The model gave no valid answer after each correction."""


def field(data: Any, name: str, kind: type | tuple[type, ...], where: str = "$") -> Any:
    """The value of `name` in the JSON object `data`; ValueError when it is missing or of
    another type. A bool is not an int here."""
    if not isinstance(data, Mapping):
        raise ValueError(f"{where} must be a JSON object")
    if name not in data:
        raise ValueError(f"{where}.{name} is missing")
    value = data[name]
    kinds = kind if isinstance(kind, tuple) else (kind,)
    if isinstance(value, bool) and bool not in kinds:
        raise ValueError(f"{where}.{name} must be {_names(kinds)}")
    if not isinstance(value, kinds):
        raise ValueError(f"{where}.{name} must be {_names(kinds)}")
    return value


def _names(kinds: tuple[type, ...]) -> str:
    words = {str: "a string", int: "an integer", list: "an array", dict: "an object"}
    return " or ".join(words.get(k, k.__name__) for k in kinds)


def final_text(turn: Any) -> str | None:
    """The final answer text of a turn record (`Session.run` without a response model)."""
    if isinstance(turn, str):
        return turn
    if not isinstance(turn, Mapping):
        raise ValueError("the turn record is not a JSON object")
    from blockether.vis.types import final_answer

    return final_answer(turn)


def parse(model: type[A], text: str | None) -> A:
    """Read one answer; ValueError says what is wrong."""
    if text is None or not text.strip():
        raise ValueError("the turn has no final answer")
    body = text.strip()
    if body.startswith("```"):
        body = body.split("\n", 1)[1] if "\n" in body else ""
        body = body.rsplit("```", 1)[0]
    try:
        data = json.loads(body)
    except json.JSONDecodeError as error:
        raise ValueError(f"the answer is not one JSON value: {error.msg}") from None
    return model.from_json(data)


def request_of(request: str, model: type[Answer]) -> str:
    return (
        f"{request}\n\n"
        "Return the final answer as exactly one JSON value matching the schema. "
        "Do not include Markdown fences, commentary, or text outside the JSON. "
        f"Match this JSON Schema:\n{json.dumps(model.json_schema(), ensure_ascii=False)}"
    )


def correction_of(problem: str, model: type[Answer]) -> str:
    return (
        f"Your previous final answer is not a valid structured result: {problem}.\n\n"
        "Answer the previous request again with exactly one corrected JSON value. "
        "Do not include Markdown fences, commentary, or text outside the JSON. "
        f"Match this JSON Schema:\n{json.dumps(model.json_schema(), ensure_ascii=False)}"
    )


def ask(
    run: Callable[[str], Any],
    request: str,
    model: type[A],
    corrections: int = MOST_CORRECTIONS,
) -> A:
    """Ask one session for an answer of type `model`. `run(text)` runs one turn of the
    same session and returns its turn record."""
    text = request_of(request, model)
    problems = []
    for _ in range(corrections + 1):
        try:
            return parse(model, final_text(run(text)))
        except ValueError as error:
            problems.append(str(error))
            text = correction_of(str(error), model)
    raise AnswerError(
        f"{model.__name__} answer is invalid after {len(problems)} attempt(s): "
        + "; ".join(problems)
    )
