# vis-review

Inspect the files a Vis session changed, run checks, and undo changes from its Review app. The write journal works without Git. In a Git work tree, the app also shows branch comparisons and Git actions.

## Install

Use the Rust Vis with Python runtime 0.5.71 or later. Review the source, then install a release. Reload Vis.

```bash
vis-agent extension install Blockether/vis-review --global --trust
```

To install a checkout, give its path: `vis-agent extension install ~/vis-review --global --trust`.

## Review a session

Open **Review** in a leader session. The app records the starting state of the workspace and updates the journal after `py3` blocks and patches. Open the leader's app to see changes from its subagents.

1. Select **This session** to review changes to files explicitly written by a session block or its subagents. **All changes** also shows edits from other processes and files produced by scripts whose output paths Review cannot identify.
2. Select a file to read its diff. Comment on a line to add a thread to the review.
3. Select **Run checks** for diff and language checks, or **Run tests** to include tests. Select **AI review** to ask a model to review the diff.

Review is a session app. Use its controls rather than tool calls in `py3`. See the [Review reference](docs/review.md) for checkpoints, keyboard shortcuts, Git actions, and undo.

## From your code

Use the SDK program when you need Review to watch a folder outside a Vis session. Install this repository in your Python environment and start the gateway. Use the URL from `vis-agent gateway status`:

```bash
python -m vis_review --global --root . --url http://127.0.0.1:7890
```

To open the app in a saved session, use `--session SESSION_ID` instead of `--global`. To open it from Python, pass a connected client and the folder to `serve`:

```python
from blockether import vis
from vis_review.program import serve

with vis.Client.gateway("http://127.0.0.1:7890") as client:
    serve(client, root=".", seconds=10)
```

Replace the example URL with your gateway URL. If the gateway requires authentication, pass its token with `token=` in Python or set `VIS_GATEWAY_TOKEN` for the CLI.

The Python example records changes for 10 seconds. The program records changes by polling the folder. To link changes to individual `py3` blocks, use the session app.

## Tests

```bash
uv sync
uv run pytest -q
```

Set `VIS_EXTENSION_SCHEMA_DIR` to `contract/schema` of a Vis checkout to also check `vis-extension.json`.
