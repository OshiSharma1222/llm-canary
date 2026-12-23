# Contributing

## Set up

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
pytest -q
```

Tests need no network, Docker or API key.

## Common changes

**Add a prompt.** Create `prompts/<name>.yaml` ([format](docs/CONFIGURATION.md#prompt-files)) and run
`python -m evals.run_offline --prompt prompts/<name>.yaml`. The console finds it by itself.

**Add a test question.** Add a line to `evals/dataset.jsonl`. Good ones come from failures you saw
in production. Check that `v1` still passes.

**Add a check.** Write a function in `app/graders.py` that returns a `CheckResult`, add it to
`online_checks`, and test one answer that passes and one that fails. It then runs in CI, on live
traffic and in the console.

**Change a limit.** Edit `k8s/app/analysis-templates.yaml`, then release one good and one bad prompt.
A gate that blocks good releases is as harmful as one that misses bad ones.

**Change the console.** Edit `console/static/` and reload. There is no build step. Insert model
output as text, never as HTML: use the `h()` helper in `app.js`.

## Pull requests

- Work on a branch, never on `main`. Keep commits small, with one change each.
- CI must pass: tests, then offline evals of the prompt in `k8s/app/rollout.yaml`, then the image build.
- Update the docs in the same pull request. `tests/test_docs.py` fails if a link breaks or an
  environment variable is not documented.
