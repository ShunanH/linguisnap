"""Integration tests run against the original FastAPI app, with fake provider only."""
import json
from fastapi.testclient import TestClient
from app import agent_app


def payload(**kwargs):
    return {"systemInstruction":"Return JSON", **kwargs}


def test_endpoint_auth_and_disabled(monkeypatch, tmp_path):
    monkeypatch.setenv("INTERNAL_API_TOKEN", "assistant-test-token")
    monkeypatch.setenv("LINGUISNAP_MEMORY_DB", str(tmp_path / "db.sqlite"))
    monkeypatch.delenv("LINGUISNAP_AGENT_ENABLED", raising=False)
    client = TestClient(agent_app.app)
    assert client.post("/agent", json=payload(mode="recall")).status_code == 401
    assert client.post("/agent", json=payload(mode="recall"), headers={"x-internal-token":"assistant-test-token"}).status_code == 404


def test_endpoint_reuse_model_and_persist(monkeypatch, tmp_path):
    monkeypatch.setenv("INTERNAL_API_TOKEN", "assistant-test-token")
    monkeypatch.setenv("LINGUISNAP_AGENT_ENABLED", "1")
    monkeypatch.setenv("LINGUISNAP_MEMORY_DB", str(tmp_path / "db.sqlite"))
    monkeypatch.setenv("DEEPSEEK_DEFAULT_KEY", "fake-key")
    seen=[]
    async def fake_post(**kwargs):
        seen.append(kwargs["payload"])
        return {"choices":[{"finish_reason":"stop","message":{"content":json.dumps({
          "correctedSentence":None,"words":[{"original":"ging","morphemes":[{"text":"ging","type":"root"}],"morphemeLogics":[],
          "gloss":"go-PST","glossLogics":[{"part":"PST","meaning":"past tense"}],"translation":"went"}],"overallTranslation":"went"})}}]}
    monkeypatch.setattr(agent_app, "post_provider_json", fake_post)
    client = TestClient(agent_app.app)
    headers = {"x-internal-token":"assistant-test-token"}
    r=client.post("/agent", json=payload(mode="analyze",text="ging",save=True),headers=headers)
    assert r.status_code == 200 and r.json()["saved_id"] == 1
    assert seen[0]["model"] == "deepseek-flash" and seen[0]["thinking"] == {"type":"disabled"}
    monkeypatch.delenv("DEEPSEEK_DEFAULT_KEY")
    r=client.post("/agent",json=payload(mode="recall",goal="PST"),headers=headers)
    assert r.status_code == 200 and r.json()["memories"][0]["source"] == "ging"
    assert r.json()["metrics"]["model_calls"] == 0 and len(seen) == 1
    assert client.get("/health").status_code == 200
    assert client.post("/agent",json=payload(mode="analyze",text="ging"),headers=headers).status_code == 503


def test_star_without_model(monkeypatch, tmp_path):
    from app.learning_agent import Memory
    monkeypatch.setenv("INTERNAL_API_TOKEN", "assistant-test-token")
    monkeypatch.setenv("LINGUISNAP_AGENT_ENABLED", "1")
    path = tmp_path / "db.sqlite"
    monkeypatch.setenv("LINGUISNAP_MEMORY_DB", str(path))
    monkeypatch.delenv("DEEPSEEK_DEFAULT_KEY", raising=False)
    client = TestClient(agent_app.app)
    headers = {"x-internal-token":"assistant-test-token"}
    analysis = {"correctedSentence":None,"words":[{"original":"ging","morphemes":[{"text":"ging","type":"root"}],"morphemeLogics":[],"gloss":"go-PST","glossLogics":[],"translation":"went"}],"overallTranslation":"went"}
    assert client.post("/agent/star", json={"source":"ging", "analysis":analysis}).status_code == 401
    r = client.post("/agent/star", json={"source":"ging", "analysis":analysis}, headers=headers)
    assert r.status_code == 200 and r.json()["starred"]
    lesson_id = r.json()["id"]
    assert Memory(path).is_starred(lesson_id)
    assert client.post("/agent/star", json={"lesson_id":lesson_id,"starred":False}, headers=headers).status_code == 200
    assert len(Memory(path).records()) == 1 and not Memory(path).is_starred(lesson_id)


def test_byok_is_transient_and_does_not_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("INTERNAL_API_TOKEN", "assistant-test-token")
    monkeypatch.setenv("LINGUISNAP_AGENT_ENABLED", "1")
    path = tmp_path / "db.sqlite"
    monkeypatch.setenv("LINGUISNAP_MEMORY_DB", str(path))
    monkeypatch.setenv("DEEPSEEK_DEFAULT_KEY", "server-only-key")
    seen = []
    async def fake_post(**kwargs):
        seen.append(kwargs["headers"]["Authorization"])
        assert "user-only-key" not in json.dumps(kwargs["payload"])
        return {"choices":[{"finish_reason":"stop","message":{"content":json.dumps({
          "correctedSentence":None,"words":[{"original":"ging","morphemes":[{"text":"ging","type":"root"}],"morphemeLogics":[],
          "gloss":"go-PST","glossLogics":[],"translation":"went"}],"overallTranslation":"went"})}}]}
    monkeypatch.setattr(agent_app, "post_provider_json", fake_post)
    client = TestClient(agent_app.app)
    headers = {"x-internal-token":"assistant-test-token", "x-assistant-api-key":"user-only-key"}
    r = client.post("/agent", json=payload(mode="analyze",text="ging",save=True), headers=headers)
    assert r.status_code == 200 and r.json()["saved_id"] == 1
    assert seen == ["Bearer user-only-key"]
    assert "user-only-key" not in r.text and b"user-only-key" not in path.read_bytes()
    r = client.post("/agent", json=payload(mode="analyze",text="ging"), headers={**headers, "x-assistant-api-key":""})
    assert r.status_code == 401 and len(seen) == 1
    r = client.post("/agent", json=payload(mode="recall",goal="PST"), headers=headers)
    assert r.status_code == 200 and len(seen) == 1
    def no_key():
        return {"x-internal-token":"assistant-test-token"}
    r = client.post("/agent", json=payload(mode="analyze",text="ging"), headers=no_key())
    assert r.status_code == 200 and seen[-1] == "Bearer server-only-key"


def test_byok_provider_rejection_does_not_use_server_key(monkeypatch, tmp_path):
    monkeypatch.setenv("INTERNAL_API_TOKEN", "assistant-test-token")
    monkeypatch.setenv("LINGUISNAP_AGENT_ENABLED", "1")
    monkeypatch.setenv("LINGUISNAP_MEMORY_DB", str(tmp_path / "db.sqlite"))
    monkeypatch.setenv("DEEPSEEK_DEFAULT_KEY", "server-only-key")
    seen = []
    async def reject(**kwargs):
        seen.append(kwargs["headers"]["Authorization"])
        raise agent_app.ProviderError(401)
    monkeypatch.setattr(agent_app, "post_provider_json", reject)
    r = TestClient(agent_app.app).post("/agent", json=payload(mode="analyze",text="ging"),
        headers={"x-internal-token":"assistant-test-token", "x-assistant-api-key":"bad-user-key"})
    assert r.status_code == 401 and seen == ["Bearer bad-user-key"]
    assert "bad-user-key" not in r.text
