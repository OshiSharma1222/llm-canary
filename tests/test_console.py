import json

from fastapi.testclient import TestClient

from console.cluster import parse_analysis, parse_failed_answer, parse_limit, parse_rollout
from console.main import app


def test_limit_is_read_from_the_analysis_template():
    assert parse_limit("len(result) == 0 || isNaN(result[0]) || result[0] >= 0.85") == (">=", 0.85)
    assert parse_limit("result[0] <= 1.5") == ("<=", 1.5)
    assert parse_limit("") is None


def test_parse_analysis_keeps_failed_measurements_and_missing_data():
    run = {
        "metadata": {"labels": {"rollouts-pod-template-hash": "abc"},
                     "annotations": {"rollout.argoproj.io/revision": "7"}, "creationTimestamp": "2026-12-23T10:00:00Z"},
        "spec": {"metrics": [{"name": "eval-pass-rate", "successCondition": "result[0] >= 0.85"}]},
        "status": {"phase": "Failed", "metricResults": [{
            "name": "eval-pass-rate", "phase": "Failed",
            "measurements": [{"value": "[NaN]", "phase": "Successful"}, {"value": "[0.65]", "phase": "Failed"}],
        }]},
    }
    parsed = parse_analysis(run)
    assert parsed["revision"] == "7"  # the hash alone is not unique: see REVISION in cluster.py
    gate = parsed["gates"][0]
    assert gate["limit"] == 0.85
    assert gate["measurements"] == [{"value": None, "ok": True}, {"value": 0.65, "ok": False}]


def test_parse_rollout_describes_steps():
    ro = {
        "metadata": {"annotations": {"rollout.argoproj.io/revision": "7"}},
        "spec": {"replicas": 5, "strategy": {"canary": {"steps": [
            {"setWeight": 20}, {"pause": {"duration": "3m"}}, {"analysis": {}},
        ]}}},
        "status": {"phase": "Paused", "stableRS": "a", "currentPodHash": "b", "currentStepIndex": 1},
    }
    assert parse_rollout(ro)["revision"] == "7"
    assert [s["kind"] for s in parse_rollout(ro)["steps"]] == ["weight", "pause", "analysis"]


def test_only_failed_evals_are_read_from_logs():
    def line(verdict):
        event = {"event": "online_eval", "question": "Refund?", "answer": "Anytime!", "verdict": verdict,
                 "failed_checks": ["grounded"]}
        return f"2026-12-23T10:00:00Z 2026-12-23 10:00:00,1 INFO llm_canary.eval {json.dumps(event)}"

    assert parse_failed_answer(line("fail"))["answer"] == "Anytime!"
    assert parse_failed_answer(line("pass")) is None
    assert parse_failed_answer("2026-12-23T10:00:00Z GET /healthz") is None


def test_compare_shows_the_risky_prompt_failing():
    with TestClient(app) as client:
        r = client.post("/api/compare", json={"question": "Can I get a refund?", "prompts": ["v1", "v3-risky"]})
        good, bad = r.json()["answers"]
        assert good["passed"] and not bad["passed"]
        assert client.post("/api/compare", json={"question": "x", "prompts": ["../secrets"]}).status_code == 404


def test_state_reports_problems_instead_of_crashing(monkeypatch):
    monkeypatch.setenv("PROMETHEUS_URL", "http://127.0.0.1:9")  # nothing listens here
    with TestClient(app) as client:
        body = client.get("/api/state").json()
        assert body["cluster"] is None
        assert body["problems"] == ["Prometheus is not reachable"]
        assert "llm-canary" in client.get("/").text
