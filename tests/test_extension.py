"""The extension door: which sessions record a journal and open the app."""

import importlib.util
import json
import os
import time
from pathlib import Path

import pytest
from blockether import vis
from blockether.vis import _extension_bindings
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012
from vis_lang_interface.tree import walked

from vis_review.recorder import Recorder

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = json.loads((ROOT / "vis-extension.json").read_text())
_SPEC = importlib.util.spec_from_file_location("vis_review_door", ROOT / "extension.py")
# The module binds the package declaration, as in the gateway.
DOOR = importlib.util.module_from_spec(_SPEC)
BINDING = _extension_bindings.PackageBindings(CONTRACT)
_TOKEN = _extension_bindings.current.set(BINDING)
try:
    _SPEC.loader.exec_module(DOOR)
finally:
    _extension_bindings.current.reset(_TOKEN)


def test_entry_binds_each_declared_callback():
    assert DOOR.ext.to_declaration() == CONTRACT
    assert sorted(BINDING.targets[cid] for cid in BINDING.callbacks) == [
        "apps/review",
        "hooks/after_step",
    ]


def test_a_jailed_worker_can_read_and_restore_the_workspace():
    # With the Vis jail on, a package without this grant saw no files, so
    # the journal recorded no change.
    row = CONTRACT["permissions"]["files"][0]
    assert {"path": "${workspace}", "mode": "read_write"}.items() <= row.items()


def test_contract_matches_extension_schema():
    schema_dir = os.environ.get("VIS_EXTENSION_SCHEMA_DIR")
    if not schema_dir:
        pytest.skip("set VIS_EXTENSION_SCHEMA_DIR to the Vis contract schema directory")
    documents = [
        json.loads(path.read_text()) for path in Path(schema_dir).glob("*.json")
    ]
    schemas = {
        doc["$id"]: Resource.from_contents(doc, default_specification=DRAFT202012)
        for doc in documents
    }
    registry = Registry().with_resources(schemas.items())
    schema = schemas["https://vis.blockether.com/schema/extension.json"].contents
    Draft202012Validator(schema, registry=registry).validate(CONTRACT)


class Session:
    def __init__(self, session_id, record):
        self.id = session_id
        self._record = record

    def read(self):
        return vis.Session._from_wire({"id": self.id, **self._record}, None)


@pytest.fixture
def door(tmp_path, monkeypatch):
    """The extension module with its journals under `tmp_path` and a record of opened apps."""
    module = DOOR
    root = tmp_path / "root"
    root.mkdir()
    (root / "base.py").write_text("b\n")
    monkeypatch.setattr(module, "RECORDER", Recorder(tmp_path / "base", files=walked))
    monkeypatch.setattr(module, "_KEYS", {})
    monkeypatch.setattr(vis.context, "session_root", lambda: root, raising=False)
    monkeypatch.delattr(vis.context, "workspace_root", raising=False)
    opened = []

    class App:
        def __init__(self, session_id, journal):
            self.session_id = session_id
            self.journal = journal
            self.view = None

        def open(self, *, checkpoint=True):
            if checkpoint:
                self.journal.checkpoint("manual", "Review opened")
            opened.append(self.session_id)
            self.view = object()
            module.RECORDER.keep(self.session_id, self)

        def is_behind(self):
            return False

        def refresh(self):
            pass

    monkeypatch.setattr(module, "_app", App)
    monkeypatch.setattr(module, "opened", opened, raising=False)
    monkeypatch.setattr(module, "root", root, raising=False)
    return module


def step(door, monkeypatch, session_id, record, rel=None):
    """One block of `session_id` and its after hook."""
    monkeypatch.setattr(vis.Session, "current", lambda: Session(session_id, record))
    start = time.time()
    if rel:
        path = door.root / rel
        path.write_text(path.read_text() + session_id + "\n")
    door.after_step(
        {
            "op": "py3",
            "args": [{"code": f"Path({rel!r}).write_text(data)"}],
            "session_id": session_id,
            "started_at": start,
            "ended_at": time.time(),
            "turn": 1,
            "iteration": 2,
            "call_id": f"call-{session_id}",
        }
    )


LEADER = {"agent": {"role": "leader", "session_id": "L", "leader_id": "L"}}
SUBAGENT = {"agent": {"role": "subagent", "session_id": "S", "leader_id": "L"}}


def test_an_open_cut_short_opens_again_at_the_next_step(door, monkeypatch):
    # Session f183fc01: the 300 s limit cut the first open short, and the app
    # stayed without a view: later blocks never opened Review again.
    made = door._app

    class CutOnce(made):
        cut = []

        def open(self, *, checkpoint=True):
            if not self.cut:
                self.cut.append(self.session_id)
                door.RECORDER.keep(self.session_id, self)
                raise KeyboardInterrupt
            super().open(checkpoint=checkpoint)

    monkeypatch.setattr(door, "_app", CutOnce)
    with pytest.raises(KeyboardInterrupt):
        step(door, monkeypatch, "L", LEADER)
    step(door, monkeypatch, "L", LEADER)
    assert door.opened == ["L"]


def test_a_subagent_records_for_its_leader_and_opens_no_app(door, monkeypatch):
    # User request: review is not available in subagents, and the review of the
    # leader shows the changes of its subagents.
    step(door, monkeypatch, "L", LEADER)
    step(door, monkeypatch, "S", SUBAGENT)
    step(door, monkeypatch, "S", SUBAGENT, "base.py")
    assert door.opened == ["L"]
    step(door, monkeypatch, "L", LEADER)
    leader = door.RECORDER.journal("L", door.root)
    assert leader.own_paths() == ["base.py"]
    assert [e.kind for e in leader.entries] == ["baseline", "team"]


def test_a_session_of_the_ai_review_records_nothing(door, monkeypatch):
    record = {
        "agent": {"role": "leader", "session_id": "R", "leader_id": "R"},
        "origin": {"kind": "extension", "extension": "vis-review", "session_id": "L"},
    }
    step(door, monkeypatch, "R", record, "base.py")
    assert door.opened == []
    assert not list(
        (door.RECORDER.journal("L", door.root).path.parent).glob("R*.jsonl")
    )


def test_a_subagent_does_not_open_a_review_app_that_it_saved_before(door, monkeypatch):
    monkeypatch.setattr(vis.Session, "current", lambda: Session("S", SUBAGENT))
    door.open_review({"session_id": "S", "key": "review"})
    assert door.opened == []


def test_the_app_opens_the_journal_of_its_root_parameter(door, monkeypatch, tmp_path):
    monkeypatch.setattr(vis.Session, "current", lambda: Session("L", LEADER))
    other = tmp_path / "other"
    other.mkdir()
    door.open_review({"session_id": "L", "key": "review", "session_root": str(other)})
    assert door.opened == ["L"]
    assert door.RECORDER.journal("L", other).entries


def test_a_reload_binds_the_declared_open_callback(monkeypatch):
    # User report: each hook failed with "on_reload must bind the app's declared open callback".
    seen = {}
    monkeypatch.setattr(
        DOOR,
        "extension_opener",
        lambda d, e, on_reload: seen.setdefault("hook", on_reload),
    )
    DOOR._opener({}, None)
    assert (
        seen["hook"]
        is BINDING.callbacks[
            next(c for c in BINDING.callbacks if BINDING.targets[c] == "apps/review")
        ]
    )


def test_auto_open_leaves_a_newer_edit_for_the_next_hook(door, monkeypatch):
    monkeypatch.setattr(vis.Session, "current", lambda: Session("L", LEADER))
    path = door.root / "base.py"
    os.utime(path, (11, 11))
    door.after_step({"session_id": "L", "started_at": 1, "ended_at": 2})
    assert door.opened == ["L"]
    assert door.RECORDER.journal("L", door.root).state == {}
    door.after_step(
        {
            "session_id": "L",
            "started_at": 10,
            "ended_at": 12,
            "call_id": "next",
            "args": [{"code": "edit('base.py', a, b)"}],
        }
    )
    [entry] = door.RECORDER.journal("L", door.root).snapshots()
    assert entry.kind == "block" and entry.call == "next"


def test_failed_block_does_not_claim_a_write_it_never_reached(door, monkeypatch):
    monkeypatch.setattr(vis.Session, "current", lambda: Session("L", LEADER))
    step(door, monkeypatch, "L", LEADER)
    start = time.time()
    (door.root / "base.py").write_text("another session's change")
    door.after_step(
        {
            "session_id": "L",
            "started_at": start,
            "ended_at": time.time(),
            "result": {"error": "failed on the first statement"},
            "args": ["raise ValueError(); Path('base.py').write_text('mine')"],
        }
    )
    journal = door.RECORDER.journal("L", door.root)
    assert journal.own_paths() == []
    assert journal.snapshots()[-1].kind == "outside"
