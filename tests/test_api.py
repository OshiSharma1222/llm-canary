from fastapi.testclient import TestClient

from app.main import app


def test_chat_healthz_and_metrics():
    with TestClient(app) as client:  # "with" runs the startup/shutdown lifespan
        assert client.get("/healthz").json()["status"] == "ok"

        r = client.post("/chat", json={"question": "How do I add a custom domain?"})
        assert r.status_code == 200
        body = r.json()
        assert "CNAME" in body["answer"]
        assert body["sources"][0] == "custom-domain"

        text = client.get("/metrics").text
        assert "llm_requests_total" in text
        assert 'llm_eval_total{pod_template_hash="local",prompt_version="v1",result="pass"} 1.0' in text


def test_empty_question_is_rejected():
    with TestClient(app) as client:
        assert client.post("/chat", json={"question": ""}).status_code == 422
