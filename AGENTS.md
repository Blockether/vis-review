# vis-review guidance

- `extension.py` is the Vis entrypoint. `vis-extension.json` declares the hook, the app and
  the app action; `extension.py` binds them by ID. The logic is in `src/vis_review/`.
- Vis installs only `requirements.lock` and the wheels in `wheelhouse/`. The Python runtime
  supplies `vis-agent` but not Pydantic, so model answers use `vis_review.answers`, not
  `response_model`. Change the lock and the wheel when the vis-lang-interface pin in
  `pyproject.toml` changes.
- A release is the tag `vVERSION`. Change `version` in `pyproject.toml` and
  `vis-extension.json` together.
- Tests: `uv run pytest -q`. They are offline.
