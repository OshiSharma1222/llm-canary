# Operations

Set up, release, watch, roll back and fix. Commands are for Windows PowerShell, run from the
project folder.

## Requirements

| To do this | You need |
|---|---|
| Replay recordings, run tests and evals | Python 3.12 |
| Compare two versions with live metrics | Docker |
| Run real canary releases | Docker, [kind](https://kind.sigs.k8s.io) and kubectl |
| Use a real model | [Ollama](https://ollama.com) or another OpenAI-compatible API |

## Set up the cluster

```powershell
.\scripts\setup-cluster.ps1    # kind, Argo Rollouts, Prometheus
.\scripts\deploy.ps1           # build the image, load it, apply k8s/app
.\scripts\console.ps1          # console at http://localhost:8080, Ctrl+C to stop
```

After changing code, run `deploy.ps1` again. The image tag stays the same, so also restart what
you changed, for example `kubectl rollout restart deployment/console -n llm-canary`.

## Release a prompt

1. Add or edit a file in `prompts/`.
2. Test it: `python -m evals.run_offline --prompt prompts/v2.yaml`
3. Release it: `.\scripts\release.ps1 -Prompt v2`
4. Watch it in the console, or with `.\scripts\watch.ps1`.

`release.ps1` changes `PROMPT_FILE` in `k8s/app/rollout.yaml` and applies it. Commit that change,
so git matches the cluster. A good release takes about 5.5 minutes.

## When a release is rolled back

Argo has already moved traffic to the stable version, so customers are safe. Then:

1. Open the Rollout tab in the console. The headline names the metric that failed.
2. **`eval-pass-rate`**: read the failed answers, and try the same questions under Compare prompts.
3. **`cost-ratio`**: compare tokens per answer. The usual cause is a longer prompt.
4. **`error-rate` or `p95-latency`**: check the model API and `kubectl logs -n llm-canary -l app=support-bot`.
5. Add the failing question to `evals/dataset.jsonl`, so CI catches it next time.
6. Put the manifest back: `.\scripts\release.ps1 -Prompt v1` (your stable version).

Until step 6 the rollout shows `Degraded`. That is expected.

## Stop a release yourself

Release the stable version again. Argo sees it is already running and drops the canary at once:

```powershell
.\scripts\release.ps1 -Prompt v1
```

## Record a release

With the console running at port 8080:

```powershell
.\scripts\release.ps1 -Prompt v3-risky
python -m console.record --name my-rollback --title "v3-risky rolled back"
```

It stops by itself when the release ends, and appears in the console's Source list. In the
cluster, it appears after the next `deploy.ps1` and console restart.

## Run without Kubernetes

```powershell
docker compose up --build
```

| Service | Address |
|---|---|
| Console | <http://localhost:8080> |
| Bot v1 and v3-risky | <http://localhost:8001/docs>, <http://localhost:8003/docs> |
| Prometheus | <http://localhost:9090> |
| Grafana | <http://localhost:3000> |

## Use a real model

```powershell
ollama pull llama3.2:3b
$env:LLM_PROVIDER = "openai"
$env:LLM_TIMEOUT_S = "180"      # on a CPU, answers take seconds
python -m evals.run_offline --prompt prompts/v1.yaml --judge
python -m evals.calibrate_judge   # check the judge before you trust it
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| Console says "Prometheus is not reachable" | Expected with no cluster: pick a recording. Otherwise check `kubectl get pods -n monitoring` |
| Port 8080 is already in use | `.\scripts\console.ps1 -Port 8081` |
| Console shows an old design | Reload with Ctrl+F5. In the cluster, run `deploy.ps1` and restart the console |
| Metrics stay at "waiting" | The first measurement comes 60 seconds after the canary starts. Then check that loadgen is running |
| `failed to connect to the docker API` | Start Docker Desktop and wait until it says the engine is running |
| `ErrImagePull` | The image is not in the cluster: run `deploy.ps1` |

More in the [troubleshooting section of the learning guide](LEARN.md#troubleshooting).

## Remove everything

```powershell
.\scripts\teardown.ps1     # deletes the kind cluster, keeps your code
docker compose down        # stops the Compose lab
```
