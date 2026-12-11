import os, re
os.environ.update(DATABASE_URL="sqlite:///:memory:", SERVER_SECRET="test-secret", BOT_SECRET="bot-secret", CODE_DELIVERY="direct")
import pytest
from fastapi.testclient import TestClient
from app import main
from app.ratelimit import limiter

sent = []
main.sender = lambda chat_id, code: sent.append((chat_id, code)) or True

@pytest.fixture()
def c():
    limiter.hits.clear(); sent.clear()
    with TestClient(main.app) as client:
        yield client

def make_user(c, name, chat_id, region="+1"):
    r = c.post("/internal/bot/register",
               json={"display_name": name, "chat_id": chat_id,
                     "tg_user_id": chat_id + 1000000, "region": region},
               headers={"X-Bot-Secret": "bot-secret"})
    assert r.status_code == 200, r.text
    return r.json()["number"], None

def login(c, number, chat_id):
    cid = c.post("/v1/auth/request-code", json={"number": number}).json()["challenge_id"]
    code = [x for x in sent if x[0] == chat_id][-1][1]
    r = c.post("/v1/auth/verify", json={"challenge_id": cid, "code": code})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}

def test_regional_numbers_unique_and_login(c):
    numbers = set()
    for i, region in enumerate(["+1", "+222", "+52", "+1"], start=1):
        number, _ = make_user(c, "x", 100 + i, region)
        numbers.add(number)
        assert number.startswith(region)
        assert re.fullmatch(r"\+(?:1|222|52)\d{9}", number)
    assert len(numbers) == 4
    n, _ = make_user(c, "Ann", 111)
    h = login(c, n, 111)
    assert c.get("/v1/me", headers=h).json()["display_name"] == "Ann"

def test_one_telegram_account_one_blackgram_account(c):
    headers = {"X-Bot-Secret": "bot-secret"}
    payload = {"tg_user_id": 777001, "chat_id": 777, "region": "+222", "display_name": "A"}
    first = c.post("/internal/bot/register", json=payload, headers=headers)
    assert first.status_code == 200
    again = c.post("/internal/bot/register", json={**payload, "region": "+52"}, headers=headers)
    assert again.status_code == 200
    assert again.json()["number"] == first.json()["number"]
    assert again.json()["region"] == "+222"
    other = c.post("/internal/bot/register",
                   json={**payload, "tg_user_id": 888001, "chat_id": 888},
                   headers=headers)
    assert other.status_code == 200
    assert other.json()["number"] != first.json()["number"]
    assert c.post("/v1/auth/register", json={"display_name": "fake"}).status_code == 403
    assert c.post("/internal/bot/register", json={**payload, "tg_user_id": 777002},
                  headers={"X-Bot-Secret": "wrong"}).status_code == 403

def test_reject_unsupported_region(c):
    r = c.post("/internal/bot/register",
               json={"tg_user_id": 1, "chat_id": 1, "region": "+888"},
               headers={"X-Bot-Secret": "bot-secret"})
    assert r.status_code == 400

def test_code_single_use_and_wrong_attempts(c):
    n, _ = make_user(c, "A", 5)
    cid = c.post("/v1/auth/request-code", json={"number": n}).json()["challenge_id"]
    code = sent[-1][1]
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert c.post("/v1/auth/verify", json={"challenge_id": cid, "code": wrong}).status_code == 401
    assert c.post("/v1/auth/verify", json={"challenge_id": cid, "code": code}).status_code == 401  # locked after 5 tries
    cid2 = c.post("/v1/auth/request-code", json={"number": n}).json()["challenge_id"]
    code2 = sent[-1][1]
    assert c.post("/v1/auth/verify", json={"challenge_id": cid2, "code": code2}).status_code == 200
    assert c.post("/v1/auth/verify", json={"challenge_id": cid2, "code": code2}).status_code == 401  # one-time

def test_code_expiry(c, monkeypatch):
    n, _ = make_user(c, "A", 6)
    cid = c.post("/v1/auth/request-code", json={"number": n}).json()["challenge_id"]
    code = sent[-1][1]
    from datetime import timedelta
    real = main.now
    monkeypatch.setattr(main, "now", lambda: real() + timedelta(seconds=301))
    assert c.post("/v1/auth/verify", json={"challenge_id": cid, "code": code}).status_code == 401

def test_request_code_rate_limit_and_no_enumeration(c):
    n, _ = make_user(c, "A", 7)
    for _ in range(3):
        assert c.post("/v1/auth/request-code", json={"number": n}).status_code == 200
    assert c.post("/v1/auth/request-code", json={"number": n}).status_code == 429
    r = c.post("/v1/auth/request-code", json={"number": "+1999999999"})   # unknown number looks the same
    assert r.status_code == 200 and "challenge_id" in r.json()

def test_chat_flow_statuses(c):
    a, _ = make_user(c, "Ann", 10); b, _ = make_user(c, "Bob", 20)
    ha, hb = login(c, a, 10), login(c, b, 20)
    m = c.post("/v1/messages", headers=ha, json={"to": b, "text": "hi", "client_id": "k1"}).json()
    assert m["status"] == "sent"
    assert c.post("/v1/messages", headers=ha, json={"to": b, "text": "hi", "client_id": "k1"}).json()["id"] == m["id"]  # idempotent
    inc = c.get("/v1/sync?after_id=0", headers=hb).json()
    assert [x["text"] for x in inc] == ["hi"]
    assert c.get("/v1/messages", params={"with_": b}, headers=ha).json()[0]["status"] == "delivered"
    assert c.get("/v1/dialogs", headers=hb).json()[0]["unread"] == 1
    c.post(f"/v1/chats/{a}/read", headers=hb, json={"up_to_id": m["id"]})
    assert c.get("/v1/messages", params={"with_": b}, headers=ha).json()[0]["status"] == "read"
    assert c.get("/v1/dialogs", headers=hb).json()[0]["unread"] == 0

def test_auth_required_and_isolation(c):
    assert c.get("/v1/me").status_code == 401
    a, _ = make_user(c, "A", 31); b, _ = make_user(c, "B", 32); x, _ = make_user(c, "X", 33)
    ha, hx = login(c, a, 31), login(c, x, 33)
    c.post("/v1/messages", headers=ha, json={"to": b, "text": "secret", "client_id": "z"})
    assert c.get("/v1/messages", params={"with_": b}, headers=hx).json() == []   # a stranger sees nothing


def test_outbox_delivery_mode(c, monkeypatch):
    monkeypatch.setenv("CODE_DELIVERY", "bot")
    n, _ = make_user(c, "A", 77)
    H = {"X-Bot-Secret": "bot-secret"}
    cid = c.post("/v1/auth/request-code", json={"number": n}).json()["challenge_id"]
    assert sent == []                                            # server did not call Telegram
    assert c.get("/internal/bot/outbox").status_code == 403
    items = c.get("/internal/bot/outbox", headers=H).json()
    assert len(items) == 1 and items[0]["chat_id"] == 77
    assert c.get("/internal/bot/outbox", headers=H).json() == []  # leased, not handed out twice
    assert c.post("/v1/auth/verify", json={"challenge_id": cid, "code": items[0]["code"]}).status_code == 200
    assert c.post(f"/internal/bot/outbox/{items[0]['id']}/ack", headers=H).status_code == 200

def test_outbox_expired_codes_are_erased(c, monkeypatch):
    monkeypatch.setenv("CODE_DELIVERY", "bot")
    n, _ = make_user(c, "A", 78)
    c.post("/v1/auth/request-code", json={"number": n})
    from datetime import timedelta
    real = main.now
    monkeypatch.setattr(main, "now", lambda: real() + timedelta(seconds=400))
    assert c.get("/internal/bot/outbox", headers={"X-Bot-Secret": "bot-secret"}).json() == []
