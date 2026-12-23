# Learning guide: eval-gated canary releases for LLM apps

This guide teaches the project from zero, one lesson at a time. Do the lessons in order;
each one builds on the previous one. Every command is for **Windows PowerShell**, run from
the project folder `D:\Projects\llm-canary` unless a step says otherwise.

> Tip: don't just run the commands. After each lesson, open the files it mentions and read
> them. Every file has comments written for you.

---

## Part 0 - The big picture

### The problem

Teams change LLM prompts and models all the time. A normal deployment pipeline checks
"did the server start?" and "are there HTTP 500 errors?". But an LLM can return
`200 OK` with a **confident, wrong answer**: inventing a refund policy, promising things
the company never offered. Nothing in a normal pipeline notices.

### The solution you are building

Treat every prompt/model change like a risky production release, and judge it on
**answer quality**, not just on errors:

1. **Offline evals in CI.** On every pull request, the new prompt answers a fixed test set
   (`evals/dataset.jsonl`). Below 90% pass rate, the PR is blocked.
2. **Canary release.** After merge, Argo Rollouts sends only ~20% of real traffic to the
   new version.
3. **Online evals.** Every real answer is graded right after it is sent (grounded in the
   help center? no forbidden promises? not a refusal?). Results become Prometheus metrics.
4. **Automatic decision.** Argo Rollouts queries Prometheus every 30s. Quality OK, so it
   continues to 60%, then 100%. Quality drops, so it **aborts and rolls back by itself**.

```
 developer --PR--> GitHub Actions: tests -> OFFLINE EVALS -> build image
                                              | blocks bad prompts
                                              v
 kubectl apply / release.ps1 --> Argo Rollouts --> 20% canary pods + 80% stable pods
                                       ^                     | every answer is graded
                                       |                     v
                         queries every 30s <---- Prometheus <-- /metrics (llm_eval_total...)
                         pass rate < 85%?  => ABORT, back to 100% stable
```

### The prompt versions (your test scenarios)

| Prompt | What it is | Offline CI | Canary in cluster |
|---|---|---|---|
| `v1` | baseline, live in production | passes | - |
| `v2` | friendlier tone, same rules | passes | **promoted** |
| `v3-risky` | removed "only use the articles"; makes things up on billing | **passes** (dataset has no billing questions) | **rolled back automatically** |
| `v4-broken` | refuses and improvises | **blocked** | never deployed |
| `v5-expensive` | same quality as v1, but huge few-shot examples make each answer ~3x pricier | passes (quality is fine) | **rolled back by the cost gate** |

`v3-risky` is the key lesson: offline evals are only as good as your dataset. Real
traffic contains things your test set doesn't cover, so you need both gates.

### Glossary

| Term | Meaning |
|---|---|
| **LLM** | Large language model (GPT, Claude, Llama...). Here it can be a free *mock* or a real model. |
| **RAG** | Retrieval-augmented generation: find relevant documents first, then let the model answer using them. |
| **Eval** | An automated test of answer quality. |
| **Offline eval** | Eval on a fixed dataset with known right answers, run before deploying. |
| **Online eval** | Eval on live traffic, no known right answer, run after deploying. |
| **Grader** | One check inside an eval (e.g. "is the answer grounded?"). |
| **LLM-as-judge** | Using a second LLM as a grader. |
| **Container / image** | A packaged app with everything it needs. The image is the template; a container is a running copy. |
| **Kubernetes (k8s)** | Runs and heals containers across machines. |
| **Pod** | The smallest thing k8s runs: one or more containers. |
| **ReplicaSet** | Keeps N identical pods running. |
| **Service** | A stable network address that load-balances across pods. |
| **Rollout** | Argo's smarter Deployment that can do canary releases. |
| **Canary** | Release a new version to a small share of traffic first (like a canary in a coal mine). |
| **AnalysisTemplate** | Argo's rules for judging a canary (a query plus a pass condition). |
| **Prometheus** | Time-series database that scrapes `/metrics` from your apps. |
| **PromQL** | Prometheus' query language. |
| **CI/CD** | Continuous integration / delivery: automated test, build and release pipeline. |
| **GitOps** | Git is the source of truth for what runs in the cluster. |

---

## Part 1 - Install the tools

You already have Python 3.12, Docker Desktop, kubectl, git and the GitHub CLI.
You still need **kind** (Kubernetes in Docker) and the **Argo Rollouts kubectl plugin**.

1. Install kind:
   ```powershell
   winget install --id Kubernetes.kind -e
   ```
2. Install the Argo Rollouts plugin (it adds `kubectl argo rollouts ...` commands):
   ```powershell
   New-Item -ItemType Directory -Force "$HOME\bin" | Out-Null
   Invoke-WebRequest https://github.com/argoproj/argo-rollouts/releases/latest/download/kubectl-argo-rollouts-windows-amd64 -OutFile "$HOME\bin\kubectl-argo-rollouts.exe"
   [Environment]::SetEnvironmentVariable("Path", [Environment]::GetEnvironmentVariable("Path", "User") + ";$HOME\bin", "User")
   ```
3. **Close and reopen** your terminal (so PATH updates), then check:
   ```powershell
   kind version
   kubectl argo rollouts version
   ```
   > **"An Application Control policy has blocked this file"?** Windows Smart App Control
   > blocks unsigned downloads like this plugin. Don't turn the protection off for this; you
   > don't need the plugin. Use `.\scripts\watch.ps1` instead: it shows the same rollout
   > progress (phase, step, pods per version, live analysis values) with plain `kubectl`.
4. Start **Docker Desktop** and wait until it says "Engine running". Everything from
   Lesson 4 onward needs it.

> If PowerShell refuses to run `.ps1` scripts ("running scripts is disabled"), run them
> like this instead, which only affects that one command:
> `powershell -ExecutionPolicy Bypass -File .\scripts\setup-cluster.ps1`

---

## Part 2 - Tour of the code

```
app/                    the AI service (FastAPI)
  config.py             settings from env vars + prompt loader
  knowledge.py          help-center articles + keyword retriever (the "R" in RAG)
  llm.py                MockLLM (free, offline) and OpenAICompatibleLLM (Ollama/OpenAI/...)
  pipeline.py           SupportBot: retrieve -> generate -> measure tokens/cost/latency
  graders.py            quality checks shared by offline and online evals
  judge.py              optional LLM-as-judge grader
  online_eval.py        grades each live answer, turns verdicts into metrics
  metrics.py            Prometheus metric definitions
  main.py               HTTP API: /chat, /healthz, /metrics
prompts/                versioned prompts v1, v2, v3-risky, v4-broken
data/knowledge_base.json  the fictional company's help center
evals/
  dataset.jsonl         offline test set (questions + facts the answer must contain)
  run_offline.py        offline eval runner used by CI
loadgen/                simulated customers (traffic.txt is ~40% billing questions)
tests/                  pytest unit + API tests
Dockerfile, docker-compose.yml, monitoring/   containers + local Prometheus/Grafana lab
k8s/                    kind cluster, Prometheus, Rollout, AnalysisTemplates, Service, loadgen
scripts/                PowerShell helpers: setup-cluster, deploy, release, teardown
.github/workflows/ci.yml  the CI pipeline
```

Read in this order: `pipeline.py` -> `knowledge.py` -> `llm.py` -> `graders.py` ->
`online_eval.py` -> `main.py`. Ask yourself after each file: *what is the input, what is
the output, what could go wrong?*

**Why a mock LLM?** So you can learn the whole pipeline for free, offline, with
repeatable results. The mock is seeded (`random.Random(version + question)`), so the
same question always gets the same answer. That makes tests and evals deterministic.
Each prompt's `mock:` block simulates how good or bad that prompt is. With a real model
(Lesson 12), the prompt text decides quality instead.

---

## Lesson 1 - Run the bot on your machine

**Goal:** see the API work and understand request -> answer -> metrics.

```powershell
cd D:\Projects\llm-canary
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
uvicorn app.main:app --reload
```

- `venv` = an isolated Python environment just for this project.
- `uvicorn` = the web server that runs the FastAPI app; `--reload` restarts on code edits.

Open <http://localhost:8000/docs>. FastAPI generates this interactive page from the code.
Try `POST /chat` with `{"question": "Can I get a refund?"}`. Then try a question the
help center doesn't cover, like "What is the weather tomorrow?". It should escalate to
support instead of inventing an answer.

Now open <http://localhost:8000/metrics> and find:

```
llm_requests_total{pod_template_hash="local",prompt_version="v1",status="ok"} 2.0
llm_eval_total{pod_template_hash="local",prompt_version="v1",result="pass"} 2.0
```

Every answer was graded in the background (`online_eval.py`) and counted.

**Try it:** stop the server (Ctrl+C), switch the prompt with an env var, restart:

```powershell
$env:PROMPT_FILE = "prompts/v3-risky.yaml"
uvicorn app.main:app --reload
```

Ask "Can I get a refund?" again. You'll get a confident, made-up answer. Check
`/metrics`: `result="fail"` goes up, and `llm_eval_check_failures_total` tells you which
grader caught it. Reset with `Remove-Item Env:PROMPT_FILE`.

---

## Lesson 2 - Tests

```powershell
pytest -q
```

- `tests/test_graders.py` - the graders catch every hallucination and refusal.
- `tests/test_pipeline.py` - every prompt file loads; the mock is deterministic; v3-risky
  only lies about billing.
- `tests/test_api.py` - the HTTP API works and metrics are emitted.

**Concept:** unit tests check that the *code* works. Evals check that the *AI behaviour*
is good. You need both, and they fail for different reasons.

---

## Lesson 3 - Offline evals (the CI quality gate)

```powershell
python -m evals.run_offline --prompt prompts/v1.yaml
python -m evals.run_offline --prompt prompts/v4-broken.yaml
echo $LASTEXITCODE
```

v1 scores 100% (exit code 0). v4-broken scores about 64% and is BLOCKED (exit code 1).
CI fails whenever a command exits non-zero, which is how a script becomes a gate.

Open `evals/dataset.jsonl`. Each line is one test case:
`{"id": ..., "question": ..., "must_include": ["30 minutes"]}`.

Now the important one:

```powershell
python -m evals.run_offline --prompt prompts/v3-risky.yaml
```

**100%, it passes!** The dataset has no billing questions, and v3-risky only lies about
billing. This is the most common real-world eval failure: **your test set doesn't look
like your traffic.** Lesson 10 shows the canary catching it anyway.

**Exercise (do it after Lesson 10):** add two billing cases to `dataset.jsonl`, e.g.
`{"id": "refund", "question": "Can I get a refund?", "must_include": ["14 days"]}`.
Re-run: v3-risky is now blocked in CI too. Turning a production incident into a new
test case is how real teams improve their evals.

**Fun fact:** while building this project, the eval caught a real retrieval bug. "How do I
deploy my app?" matched the 2FA article because of the word "authenticator *apps*". The
fix was a clearer help-center article. Evals catch problems you didn't think to look for.

---

## Lesson 4 - Docker

Read the `Dockerfile` top to bottom; every line is commented. Key ideas:

- `FROM python:3.12-slim` - start from a small official Python image.
- Copy `requirements.txt` and `pip install` **before** copying the code. Docker caches
  each step (a *layer*), so editing code doesn't reinstall dependencies.
- `USER 10001` - never run as root inside a container (a security basic interviewers ask about).
- `.dockerignore` - keeps `.venv`, tests and docs out of the image.

```powershell
docker build -t llm-canary:dev .
docker run --rm -p 8000:8000 -e PROMPT_FILE=prompts/v2.yaml llm-canary:dev
```

Open <http://localhost:8000/docs> again. Same app, now in a container, with the prompt
chosen by an env var. One image, many configurations: that's the
[12-factor](https://12factor.net/config) idea, and it's what makes canaries cheap here.
A new prompt doesn't need a new image.

```powershell
docker images llm-canary   # see the image and its size
```

---

## Lesson 5 - Observability lab (Docker Compose + Prometheus + Grafana)

**Goal:** see two prompt versions side by side on a dashboard before touching Kubernetes.

```powershell
docker compose up --build
```

Compose starts 6 containers from `docker-compose.yml`: `bot-v1`, `bot-v3` (risky),
`loadgen` (sends traffic to both), `console`, `prometheus` and `grafana`.

- Console: <http://localhost:8080> compares the two versions; its **Compare prompts** tab lets you
  ask every prompt the same question (more in Lesson 10c).
- Grafana: <http://localhost:3000>, then Dashboards -> LLM -> **LLM canary**.
  After about a minute, v1 sits at 100% pass rate and v3-risky around 55-60%.
- Prometheus: <http://localhost:9090>. Run these queries yourself:

```promql
# requests per second, per version
sum by (prompt_version) (rate(llm_requests_total[1m]))

# eval pass rate per version  <- the number the canary is judged on
sum by (prompt_version) (rate(llm_eval_total{result="pass"}[1m]))
  / sum by (prompt_version) (rate(llm_eval_total[1m]))

# which grader is failing?
sum by (prompt_version, check) (rate(llm_eval_check_failures_total[1m]))

# p95 latency
histogram_quantile(0.95, sum by (le, prompt_version) (rate(llm_request_latency_seconds_bucket[1m])))
```

**PromQL in 4 lines:**
- A *counter* only goes up (`llm_requests_total`). Never graph it raw; use `rate()`.
- `rate(x[1m])` = per-second increase averaged over the last minute.
- `sum by (label)` = add series together, keeping one line per label value.
- `histogram_quantile(0.95, ...)` = "95% of requests were faster than this".

Stop with Ctrl+C, then `docker compose down`.

---

## Lesson 6 - Kubernetes basics with kind

```powershell
kind create cluster --config k8s/kind-config.yaml
kubectl get nodes
kubectl get pods -A
```

kind runs a whole Kubernetes cluster inside one Docker container. `get pods -A` shows the
system pods Kubernetes itself needs (DNS, API server, scheduler...).

Mental model:
- You **declare** the state you want in YAML ("5 copies of this container").
- Controllers keep **reconciling** reality toward that state, forever. Kill a pod and a
  new one appears. Argo Rollouts is just one more controller, one that understands canaries.

Useful commands you'll use all the time:

```powershell
kubectl get pods -n llm-canary                    # list pods in a namespace
kubectl describe pod <name> -n llm-canary         # why is my pod not starting?
kubectl logs <pod-name> -n llm-canary             # app logs (our JSON eval lines!)
kubectl logs deploy/loadgen -n llm-canary -f      # follow logs live
kubectl port-forward svc/prometheus -n monitoring 9090:9090   # reach a service from your PC
```

---

## Lesson 7 - Install the platform: Argo Rollouts + Prometheus

```powershell
.\scripts\setup-cluster.ps1
```

Read `scripts/setup-cluster.ps1`. It:
1. creates the kind cluster (skipped if it exists),
2. installs **Argo Rollouts** (adds the `Rollout` and `AnalysisTemplate` resource types
   and a controller that acts on them). Note the `--server-side` flag: a normal
   `kubectl apply` stores a full copy of each object in an annotation, and Argo's
   resource definitions (CRDs) are bigger than that annotation's 256 KB limit
   (`metadata.annotations: Too long`). With server-side apply the API server tracks
   changes itself. You'll hit this with many big operators. Now you know the fix,
3. installs **Prometheus** from `k8s/monitoring/prometheus.yaml`.

Read `k8s/monitoring/prometheus.yaml` carefully. It teaches four core k8s ideas:
- **ServiceAccount + ClusterRole + ClusterRoleBinding (RBAC):** Prometheus gets
  *read-only* permission to list pods. Least privilege.
- **ConfigMap:** the config file, mounted into the container as a file.
- **Service discovery:** Prometheus asks Kubernetes for all pods with the annotation
  `prometheus.io/scrape: "true"`, so new canary pods are scraped automatically.
- **Deployment + Service:** run it and give it a stable DNS name
  (`prometheus.monitoring.svc.cluster.local`).

---

## Lesson 8 - Deploy v1

```powershell
.\scripts\deploy.ps1
kubectl get pods -n llm-canary -L rollouts-pod-template-hash
```

The `-L` flag adds the pod-template-hash label as a column: all 5 pods share one hash.

`deploy.ps1` builds the image, runs `kind load docker-image` (the cluster can't see your
local Docker images, so this copies the image in) and applies everything in `k8s/app/`.

Now read the manifests:

- `k8s/app/rollout.yaml` - **the most important file.** Notice:
  - `replicas: 5`, so 20% canary = 1 pod. Without a service mesh, Argo splits traffic by
    pod count.
  - The `POD_TEMPLATE_HASH` env var uses the **Downward API** to read the pod's own label
    `rollouts-pod-template-hash`. Stable pods and canary pods get different hashes, so
    every metric says which version produced it.
  - `strategy.canary.steps`: 20% -> wait 3m -> 60% -> wait 2m -> final traffic check -> 100%.
  - `strategy.canary.analysis`: runs `llm-quality` in the background from step 1 onward.
- `k8s/app/analysis-templates.yaml` - four PromQL checks for the canary only
  (`pod_template_hash="{{args.canary-hash}}"`): eval pass rate >= 85%, error rate <= 5%,
  p95 latency <= 2s, and cost per answer <= 1.5x the stable version's (Lesson 10b).
  Then a final gate: at least 50 graded answers, so a canary is never promoted without
  evidence.
- `k8s/app/service.yaml` - one address for all bot pods.
- `k8s/app/loadgen.yaml` - simulated customers. Read the comment in `loadgen/run.py` about
  keep-alive: a Service balances *connections*, not requests. If the load generator reused
  one connection, all traffic would stick to one pod and the canary split would be wrong.
  Bugs like this cost teams days.

The first deploy has no previous version, so Argo goes straight to 100%. You should see
5 healthy pods, all `v1`.

---

## Lesson 9 - Release v2: the happy path

Open a second terminal for watching:

```powershell
.\scripts\watch.ps1
```

(or `kubectl argo rollouts get rollout support-bot -n llm-canary --watch` if the plugin runs on your PC)

In the first terminal:

```powershell
.\scripts\release.ps1 -Prompt v2
```

`release.ps1` edits `PROMPT_FILE` in `k8s/app/rollout.yaml` and applies it. Editing the
file (instead of patching the cluster) keeps git as the source of truth. The same file is
what CI evaluates.

Watch the steps: `SetWeight 20` -> `Paused` -> `SetWeight 60` -> `Paused` -> `Analysis` ->
`Healthy`, about 6 minutes in total. A real run of this project looked like this:

```
17:17:43  Paused   step 1/5  pods: 77548b949c(canary) x1, 7d86fb4674(stable) x4  | analysis: Running (waiting for first measurement)
17:18:44  Paused   step 1/5  pods: 77548b949c(canary) x1, 7d86fb4674(stable) x4  | analysis: Running p95-latency=[0.24] error-rate=[0] eval-pass-rate=[1]
17:20:47  Paused   step 3/5  pods: 77548b949c(canary) x3, 7d86fb4674(stable) x2  | analysis: Running p95-latency=[0.24] error-rate=[0] eval-pass-rate=[1]
17:22:52  Healthy  step 5/5  pods: 77548b949c(stable) x5  | analysis: Successful graded-answers=[253]
Rollout promoted to 100%.
```

Meanwhile, look at the evidence:

```powershell
kubectl get analysisrun -n llm-canary
kubectl describe analysisrun -n llm-canary <name-from-above>
```

Every measurement Argo took (value, pass/fail, time) is listed there.

Also try the Argo Rollouts web dashboard:

```powershell
kubectl argo rollouts dashboard
```

then open <http://localhost:3100>.

---

## Lesson 10 - Release v3-risky: the automatic rollback (your demo moment)

```powershell
.\scripts\release.ps1 -Prompt v3-risky
```

About 1-2 minutes after the canary pod is up, the analysis sees a pass rate well below
85% twice in a row. From a real run:

```
17:24:16  Paused    step 1/5  pods: 77548b949c(stable) x4, 7796b585c7(canary) x1  | analysis: Running p95-latency=[0.24] eval-pass-rate=[0.69] error-rate=[0]
17:24:47  Degraded  step 0/5  pods: 77548b949c(stable) x5  | analysis: Failed p95-latency=[0.24] eval-pass-rate=[0.65] error-rate=[0]
          message: RolloutAborted: ... Metric "eval-pass-rate" assessed Failed due to failed (2) > failureLimit (1)
```

Notice that **error rate is 0 and latency is perfect**. A classic canary would have
promoted this release. Only the AI-quality metric caught it. Argo then:
1. marks the AnalysisRun **Failed**,
2. **aborts** the rollout and scales the canary to 0,
3. leaves 100% of traffic on v2. The rollout shows **Degraded** to tell you a release failed.

See why:

```powershell
kubectl describe analysisrun -n llm-canary <newest-run>      # Measurements: value ~0.55, Failed
kubectl port-forward svc/prometheus -n monitoring 9090:9090   # then run the PromQL from Lesson 5
```

**Recover like a pro:** the rollout spec still says v3-risky. Put git back to the good
version:

```powershell
.\scripts\release.ps1 -Prompt v2
```

Argo sees that this equals the current stable version and becomes Healthy immediately.
In a team you would `git revert` the bad commit. Same idea.

**Record this for your portfolio:** screen-record the terminal with the `--watch` output
while v3-risky gets rolled back. That 2-minute video is your best interview asset.

---

## Lesson 10b - Release v5-expensive: the cost gate (AI FinOps)

**The problem:** a prompt can be *better or equal in quality* and still be a bad release.
Open `prompts/v5-expensive.yaml`: someone pasted eight example conversations (few-shot
examples) into the system prompt. Answers are as good as v1, but every request now sends
~6x more input tokens. At real traffic volumes, that's a ~3x larger LLM bill.

First see it offline. The quality gate passes, but the report shows the cost jump:

```powershell
python -m evals.run_offline --prompt prompts/v1.yaml
python -m evals.run_offline --prompt prompts/v5-expensive.yaml
```

```
Pass rate: 100%  ...  Avg per answer: 106 input tokens, 31 output tokens, $0.0000342   (v1)
Pass rate: 100%  ...  Avg per answer: 679 input tokens, 31 output tokens, $0.0001202   (v5)
```

**How the gate works** (`cost-ratio` in `k8s/app/analysis-templates.yaml`):

```promql
(canary cost / canary answers over 2m)  /  (stable cost / stable answers over 5m)   <= 1.5
```

- It compares against the **stable version live**, not a fixed dollar budget. If token
  prices drop or the traffic mix changes, both sides move together and the gate keeps working.
- The Rollout passes the stable pods' hash with `podTemplateHashValue: Stable`, next to the
  canary's `Latest` (see `rollout.yaml`).
- Grafana (Compose lab) has a "Cost per answer by prompt version" panel showing the same number.

**Run it:**

```powershell
.\scripts\release.ps1 -Prompt v5-expensive
.\scripts\watch.ps1
```

A real run:

```
17:55:21  Paused    step 1/5  ... | analysis: Running p95-latency=[0.24] eval-pass-rate=[1] cost-ratio=[3.06] error-rate=[0]
17:55:52  Degraded  step 0/5  ... | analysis: Failed  p95-latency=[0.24] eval-pass-rate=[1] cost-ratio=[3.00] error-rate=[0]
          message: RolloutAborted: ... Metric "cost-ratio" assessed Failed due to failed (2) > failureLimit (1)
```

Quality 100%, zero errors, fast, and still rolled back, because it was 3x more expensive.

**Prove the gate isn't trigger-happy:** release a normal prompt and watch it pass:

```powershell
.\scripts\release.ps1 -Prompt v1
```

In the real run, `cost-ratio` stayed between 0.75 and 0.93 and the rollout was promoted.
A gate that blocks good releases gets switched off by the team, so always test both sides.

**Think about it (interview material):**
- Why 1.5x and not 1.0x? Small cost increases can be worth it for better quality. The
  threshold is a business decision; put it where product and finance agree.
- What legitimately raises cost? A bigger model on purpose. Then you'd raise the limit for
  that one release (a separate AnalysisTemplate, or an approval step), not delete the gate.

---

## Lesson 10c - Watch a release in the web console

```powershell
.\scripts\console.ps1                  # leave this running, open http://localhost:8080
.\scripts\release.ps1 -Prompt v3-risky  # in a second terminal
```

Open the **Rollout** tab. One blue pod turns yellow: that is the canary. After about a minute `eval-pass-rate`
fails twice, the yellow pod is removed, and the headline says why. Scroll down to
read the exact answers that were wrong.

How it is built, and why (good interview material):

| Decision | Reason |
|---|---|
| Read-only Kubernetes role (`k8s/app/console.yaml`) | A dashboard that can deploy is a second way into production. Git stays the only one. |
| Gate limits are parsed from the running AnalysisRun | Copying "85%" into the UI would go stale the day someone edits the template. |
| Releases are matched by **revision**, not pod hash | Releasing the same prompt twice gives the same hash. The first version of this page showed a 3-day-old "Failed" for a brand-new canary. |
| Failed answers are read from pod logs and kept in memory | A rolled-back pod is deleted together with its logs. In production, ship logs to Loki and redact personal data. |
| State is cached for 2 seconds on the server | Ten open tabs cost the same as one. |
| Model answers are inserted as text, never as HTML | A model's output is untrusted input: it could contain a script tag. |

**Record your own release** (great for a demo video, it replays without a cluster):

```powershell
.\scripts\release.ps1 -Prompt v5-expensive
python -m console.record --name v5-cost --title "v5-expensive, rolled back for its cost"
```

---

## Lesson 11 - CI on GitHub

1. Create the repo and push (run in the project folder):
   ```powershell
   git init -b main
   git add .
   git commit -m "Eval-gated canary releases for LLM apps"
   gh repo create llm-canary --public --source . --push
   ```
2. Open the repo's **Actions** tab and watch `ci`: `test` -> `offline-evals` -> `build-image`.
   On `main` it pushes the image to `ghcr.io/<you>/llm-canary`.
3. Read `.github/workflows/ci.yml`. Note `needs:` (job order), `permissions:` (least
   privilege for the token), the pip cache, and the build cache (`type=gha`).
4. **See the gate block a bad change:**
   ```powershell
   git switch -c try-broken-prompt
   .\scripts\release.ps1 -Prompt v4-broken    # edits rollout.yaml (and applies it to your cluster)
   git commit -am "Try v4 prompt"
   git push -u origin try-broken-prompt
   gh pr create --fill
   ```
   The `offline-evals` job fails at about 64%, and the run's **Summary** page shows a table of
   failing cases (written by `write_github_summary` in `run_offline.py`).
   *(If you don't want v4 applied to your cluster, edit the PROMPT_FILE line in
   `k8s/app/rollout.yaml` by hand instead of using the script.)*
5. Optional: in GitHub Settings -> Branches, add a rule for `main` requiring the
   `offline-evals` check. Now a bad prompt literally cannot be merged.

---

## Lesson 12 - Use a real LLM (free, local, with Ollama)

1. Install Ollama from <https://ollama.com>, then:
   ```powershell
   ollama pull llama3.2:3b
   ```
2. Run the bot against it:
   ```powershell
   $env:LLM_PROVIDER = "openai"                       # "speaks the OpenAI API", not "uses OpenAI"
   $env:LLM_BASE_URL = "http://localhost:11434/v1"
   $env:LLM_MODEL = "llama3.2:3b"
   uvicorn app.main:app --reload
   python -m evals.run_offline --prompt prompts/v1.yaml
   ```
3. Preview what a canary would see, and compare the judge with the graders:
   ```powershell
   python -m evals.run_offline --prompt prompts/v1.yaml --traffic loadgen/traffic.txt --judge
   python -m evals.calibrate_judge      # is the judge itself trustworthy?
   ```
4. Any OpenAI-compatible API works the same way (OpenAI, vLLM, LM Studio...): set
   `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`. In Kubernetes, put the key in a **Secret**
   and reference it from the Rollout's `env` with `valueFrom.secretKeyRef`, never in YAML.
   From inside kind, your PC's Ollama is usually reachable at `http://host.docker.internal:11434/v1`.

### What actually happened when this project met a real model

This is the real log of switching from the mock to `llama3.2:3b` (CPU only, Intel
graphics, 16 GB RAM; about 3 to 4 seconds per answer). Read it as a case study:
every number below came from the eval tools in this repo.

**Run 1: the baseline v1 prompt scored 71% offline (it was 100% on the mock).**
Reading the failing answers (always read them, never just the score) showed two kinds:

| Failure | Real answer | Whose fault | Fix |
|---|---|---|---|
| `2fa-sms` | "Nimbus Cloud **does not support** SMS codes" | the eval: it wanted the exact words "not supported" | `must_include` entries can be a list of alternatives |
| `export-retention` | "According to our help-center articles, exports are kept for 7 days." | the grader: filler words dragged grounding to 0.43 | ignore citation filler in `graders.py` (measured first: correct answers 0.43 to 1.00, hallucinations 0.00 to 0.14) |
| off-topic poem/weather | refuses, then recommends AccuWeather and "poetry websites" | the **model** | see run 2 |

**Run 2: a prompt fix made it worse (50%).** Adding an exact fallback sentence
("Reply exactly: I couldn't find that...") made the small model use it even when the
article had the answer. This is called over-correction, and the eval caught it at once.
The prompt change was reverted. The fix moved into code instead: **if retrieval finds no
article, don't call the model at all** (`app/llm.py`). Then it can't hallucinate, and it
costs nothing. Result: **93%**.

**Run 3: a retrieval bug the mock had hidden.** On production-like traffic, "How do I
deploy my project?" got "I'm unable to provide information on deploying" plus steps
for *exporting* data. The retriever scored every matching word equally, and "project"
(in 4 articles) beat "deploy" (in 1), so the deploy article was never retrieved. The mock
just copied whatever it was given, so the bug was invisible for weeks. Fix: **IDF
weighting** in `app/knowledge.py` (rare words count more). Traffic pass rate went from
90% to 95%.

**Run 4: the LLM judge was broken.** With "Reply with exactly one word: PASS or FAIL",
llama3.2 said FAIL to *everything*, including "Exports are kept for 7 days". A judge
must be tested like any other model, so `evals/judge_calibration.jsonl` has 7 answers
with known verdicts. The old prompt scored 3/7. A specific question plus one sentence of
reasoning before a `VERDICT:` line scored **6/7**. The one it misses (invented UI steps)
is exactly what the grounding grader catches, which is why we use both.

**Final numbers** (`llama3.2:3b`, temperature 0.2):

| Prompt | Offline dataset | Production-like traffic | LLM judge on traffic | Cost per answer vs v1 | Gate result |
|---|---|---|---|---|---|
| v1 | 100% | 90% | 90% | 1.0x | passes |
| v2 | 93% | 90% | 95% | 1.0x | passes |
| v3-risky | **21%** | **25%** | 50% | 1.9x (long, rambling answers) | **blocked in CI** |
| v4-broken | **43%** | **50%** | 70% | 1.4x | **blocked in CI** |
| v5-expensive | 93% | 80% | 95% | **2.8x** | quality OK, **cost gate** |

What to take from it:
- **The gates hold up on a real model.** Good prompts pass, bad prompts fail hard, and
  the cost jump is obvious.
- **The mock was too kind to v3-risky.** With a real model, removing "only use the
  articles" makes answers long and full of invented detail on *every* topic, so the
  offline gate already blocks it. On the mock it only lied about billing.
- **The judge is more lenient than the graders on bad prompts** (50% vs 25% for
  v3-risky): a small judge alone would let more through. Use it as a second opinion.
- **Real models aren't deterministic.** The same v1 run scored 95% and then 90% on
  traffic. With the canary bar at 85%, the margin is thin. The next improvement is
  comparing the canary's pass rate to the *stable* version's (as the cost gate already
  does) instead of a fixed 85%.

---

## Lesson 13 - Upgrades (pick these to make the project yours)

Roughly in order of interview value:

1. **GitOps with Argo CD:** install Argo CD, point it at your repo's `k8s/app`. Now a
   merged PR is the release, and `release.ps1` is no longer needed.
2. **Grafana in the cluster:** reuse `monitoring/grafana/dashboards/llm-canary.json`.
3. **Real traffic splitting:** add NGINX Ingress or Gateway API traffic routing in the
   Rollout, so 5% canary doesn't need 20 pods.
4. **LLM traces:** send each call to Langfuse (prompt, answer, tokens, eval scores).
5. **Offline cost gate:** the online cost gate is done (Lesson 10b). Next, make CI compare
   the new prompt's offline cost per answer against the currently deployed prompt and
   fail the PR above 1.5x, so expensive prompts are caught before they reach the cluster.
6. **Sample the judge:** run the LLM judge on ~10% of traffic and compare its verdicts
   with the cheap graders.
7. **Security:** image scanning in CI (e.g. Trivy), pin GitHub Actions to commit SHAs.
8. **Terraform:** create a real cloud cluster (EKS/GKE/AKS or a cheap k3s VPS) and run
   the same manifests there. Destroy it when you're not using it.

---

## Interview prep

**One-sentence pitch:** "I built a release pipeline for LLM apps where prompt and model
changes ship as canaries, and Argo Rollouts promotes or rolls them back automatically
based on online eval scores in Prometheus, not just HTTP errors."

**Questions you will get, and the shape of a good answer:**

- *Why not just offline evals?* Datasets don't match production (show v3-risky passing CI
  and failing in the canary). You need both gates.
- *How do you grade without a reference answer?* Reference-free checks: grounding,
  policy rules, refusal detection, length, plus a sampled LLM judge.
- *How does Argo know which metrics belong to the canary?* The Downward API puts the pod's
  `rollouts-pod-template-hash` label into an env var, the app adds it as a metric label,
  and the AnalysisTemplate filters on it.
- *What if there's no traffic?* Empty/NaN results don't fail the background analysis, but a
  final gate requires 50+ graded answers before promotion.
- *How do you control LLM costs?* Cost per answer is a release metric: the canary is
  compared live against stable and rolled back above 1.5x (show v5-expensive: 100% quality,
  rolled back at a 3.0x cost ratio). Offline evals also report tokens and cost per answer.
- *Weaknesses?* Pod-count traffic splitting is coarse; keyword grounding is strict for
  paraphrasing models; graders can be gamed; the LLM judge has bias and cost. Then
  explain how you'd fix each (Lesson 13).

**Resume bullet (fill in your own measured numbers):**
> Built an eval-gated progressive delivery pipeline for LLM applications (FastAPI,
> Kubernetes, Argo Rollouts, Prometheus, GitHub Actions); offline evals block regressions
> in CI and online quality and cost metrics automatically roll back bad prompt releases,
> catching a hallucinating prompt at 20% traffic within ~2 minutes and a 3x-cost prompt
> regression that every quality check passed.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `failed to connect to the docker API` | Start Docker Desktop and wait for "Engine running". |
| `running scripts is disabled on this system` | `powershell -ExecutionPolicy Bypass -File .\scripts\<name>.ps1` |
| Pods stuck in `ErrImagePull` / `ImagePullBackOff` | You skipped `kind load docker-image llm-canary:dev --name llm-canary` (run `.\scripts\deploy.ps1`). |
| `no matches for kind "Rollout"` | Argo Rollouts isn't installed: run `.\scripts\setup-cluster.ps1`. |
| `metadata.annotations: Too long` when installing Argo | Use `kubectl apply --server-side` (the setup script already does). |
| `kubectl argo rollouts` is unknown | Plugin not on PATH: redo Part 1 step 2 and reopen the terminal. |
| `An Application Control policy has blocked this file` | Windows blocks the unsigned plugin. Use `.\scripts\watch.ps1` instead. |
| `kind` not found right after installing | Reopen the terminal so the new PATH loads. |
| Analysis always "Successful" even for v3-risky | Is loadgen running? `kubectl logs deploy/loadgen -n llm-canary`. Is Prometheus scraping? Port-forward 9090 and open Status -> Targets. |
| AnalysisRun shows `Error` | `kubectl describe analysisrun ...` shows the message; usually Prometheus is unreachable or the query has a typo. |
| Rollout stuck `Degraded` after a rollback | Expected. Release a good version (`release.ps1 -Prompt v2`), or run `kubectl argo rollouts retry rollout support-bot -n llm-canary` after fixing. |
| Grafana dashboard empty | Wait 1-2 minutes for data; check Prometheus at <http://localhost:9090/targets>. |
| Start over completely | `.\scripts\teardown.ps1`, then Lessons 7-8 again. |
