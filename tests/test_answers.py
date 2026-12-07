"""Typed model answers without Pydantic, which the Vis Python runtime does not supply."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from vis_review import answers
from vis_review.ai import AiReview
from vis_review.app import CommitMessage

ROOT = Path(__file__).resolve().parents[1]


def turn(text):
    """A completed turn record with one answer."""
    return {
        "status": "completed",
        "content": [{"type": "conversation", "phase": "answer", "text": text}],
    }


def test_the_extension_loads_without_pydantic():
    # User report: vis-review did not load in the Rust Vis: No module named 'pydantic'.
    code = (
        "import json, sys\n"
        "sys.modules['pydantic'] = None\n"
        "from runpy import run_path\n"
        "from blockether.vis import _extension_bindings as b\n"
        f"contract = json.loads(open({str(ROOT / 'vis-extension.json')!r}).read())\n"
        "token = b.current.set(b.PackageBindings(contract))\n"
        f"run_path({str(ROOT / 'extension.py')!r})\n"
        "b.current.reset(token)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env={"PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr


def test_ask_reads_the_final_answer_with_the_schema_in_the_request():
    sent = []

    def run(text):
        sent.append(text)
        return turn(json.dumps({"summary": "Fine.", "findings": []}))

    answer = answers.ask(run, "Review it.", AiReview)
    assert answer == AiReview(summary="Fine.", findings=[])
    assert sent[0].startswith("Review it.") and '"still_open"' in sent[0]


def test_ask_accepts_a_fenced_answer():
    answer = answers.ask(
        lambda _: turn('```json\n{"message": "fix: x"}\n```'), "Msg.", CommitMessage
    )
    assert answer.message == "fix: x"


def test_ask_sends_the_problem_and_takes_the_corrected_answer():
    replies = iter(
        [
            turn('{"summary": "x", "findings": [{"path": "a", "line": -1}]}'),
            turn(
                '{"summary": "x", "findings": '
                '[{"path": "a", "line": 1, "level": "error", "message": "m"}]}'
            ),
        ]
    )
    sent = []

    def run(text):
        sent.append(text)
        return next(replies)

    answer = answers.ask(run, "Review it.", AiReview)
    assert answer.findings[0].level == "error"
    assert "$.findings[0]" in sent[1] and "not a valid structured result" in sent[1]


def test_ask_stops_after_the_corrections():
    sent = []

    def run(text):
        sent.append(text)
        return turn("I think it is fine.")

    with pytest.raises(answers.AnswerError, match="after 3 attempt"):
        answers.ask(run, "Review it.", AiReview)
    assert len(sent) == 3


@pytest.mark.parametrize(
    "data, problem",
    [
        ({"findings": []}, "$.summary is missing"),
        ({"summary": 1, "findings": []}, "$.summary must be a string"),
        ({"summary": "s", "findings": [], "still_open": [True]}, "still_open"),
        (
            {
                "summary": "s",
                "findings": [{"path": "a", "line": 1, "level": "bad", "message": "m"}],
            },
            "$.findings[0].level",
        ),
    ],
)
def test_the_review_reader_names_the_wrong_field(data, problem):
    with pytest.raises(
        ValueError, match=problem.replace("$", r"\$").replace("[", r"\[")
    ):
        AiReview.from_json(data)
