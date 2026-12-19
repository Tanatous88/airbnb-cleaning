"""The read-only /api/hq endpoints Three Forks HQ calls: token check and contents."""

import pytest
from fastapi.testclient import TestClient

from app import main
from conftest import add_stay, day, unit_id

TOKEN = "test-hq-token-0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("GREETING_STUDIO_HQ_TOKEN", TOKEN)
    return TestClient(main.app)  # no `with`: startup (scheduler) does not run


def test_no_token_configured_means_link_off(conn, monkeypatch):
    monkeypatch.delenv("GREETING_STUDIO_HQ_TOKEN", raising=False)
    c = TestClient(main.app)
    assert c.get("/api/hq/summary", headers=AUTH).status_code == 503
    assert c.get("/api/hq/stays?codes=HMX", headers=AUTH).status_code == 503


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer wrong"},
        {"Authorization": TOKEN},
        {"Authorization": f"Basic {TOKEN}"},
    ],
)
def test_bad_or_missing_token_rejected(client, headers):
    assert client.get("/api/hq/summary", headers=headers).status_code == 401
    assert client.get("/api/hq/stays?codes=HMX", headers=headers).status_code == 401


def test_other_endpoints_unchanged(client):
    # The token only guards /api/hq; the app's own page and API work as before.
    assert client.get("/api/units").status_code == 200


def test_stays_by_code(conn, client):
    sid = add_stay(conn, "The Cottage", "Dana Fox", 1, 3, code="HMAAA111")
    conn.execute(
        "UPDATE stays SET status = 'drafted', draft_greeting = 'Hi Dana' WHERE id = ?",
        (sid,),
    )
    conn.execute(
        "INSERT INTO daily_queue (stay_id, unit_id, guest_name, checkin_date, message, status, created_at) "
        "VALUES (?, ?, 'Dana Fox', ?, 'Hi Dana', 'ready', ?)",
        (sid, unit_id(conn, "The Cottage"), day(0), day(0)),
    )
    conn.commit()
    add_stay(conn, "The Studio", "Other Guest", 5, 7, code="HMBBB222")

    r = client.get("/api/hq/stays?codes=hmaaa111,HMZZZ999", headers=AUTH)
    assert r.status_code == 200
    stays = r.json()["stays"]
    assert len(stays) == 1
    s = stays[0]
    assert (
        s["code"] == "HMAAA111"
        and s["unit"] == "The Cottage"
        and s["guest_name"] == "Dana Fox"
    )
    assert s["greeting"] == {
        "status": "drafted",
        "draft": "Hi Dana",
        "sent_at": "",
        "due": True,
    }
    assert s["queue"][0]["status"] == "ready"
    assert s["review"]["days_left"] is None
    assert s["airbnb_url"].endswith("/HMAAA111")


def test_stays_review_window_and_drafts(conn, client):
    sid = add_stay(conn, "The Studio", "Pat Lee", -5, -2, code="HMCCC333")
    conn.execute(
        "INSERT INTO reviews (stay_id, humor_level, content, created_at) VALUES (?, 'subtle', 'Great guest', ?)",
        (sid, day(0)),
    )
    conn.execute(
        "INSERT INTO sent_greetings (stay_id, content, sent_at) VALUES (?, 'Hi', '2026-01-01T07:00:00')",
        (sid,),
    )
    conn.commit()
    s = client.get("/api/hq/stays?codes=HMCCC333", headers=AUTH).json()["stays"][0]
    assert s["review"]["days_left"] == 12
    assert s["review"]["drafts"][0]["content"] == "Great guest"
    assert s["greeting"]["sent_at"] == "2026-01-01T07:00:00"


def test_stays_needs_codes(client):
    assert client.get("/api/hq/stays", headers=AUTH).status_code == 400
    many = ",".join(f"HM{i:06d}" for i in range(201))
    assert client.get(f"/api/hq/stays?codes={many}", headers=AUTH).status_code == 400


def test_summary(conn, client):
    sid = add_stay(conn, "The Cottage", "Dana Fox", 0, 2, code="HMEEE555")
    conn.execute(
        "INSERT INTO daily_queue (stay_id, unit_id, guest_name, checkin_date, message, status, created_at) "
        "VALUES (?, ?, 'Dana Fox', ?, 'Hi', 'needs_setup', ?)",
        (sid, unit_id(conn, "The Cottage"), day(0), day(0)),
    )
    conn.commit()
    add_stay(conn, "The Studio", "Pat Lee", -4, -1, code="HMFFF666")
    add_stay(conn, "The Studio", "Too Old", -40, -30, code="HMGGG777")
    body = client.get("/api/hq/summary", headers=AUTH).json()
    assert [q["code"] for q in body["queue"]] == ["HMEEE555"]
    assert body["queue"][0]["status"] == "needs_setup"
    assert [r["code"] for r in body["reviews_due"]] == ["HMFFF666"]
    assert body["reviews_due"][0]["days_left"] == 13
    assert body["reviews_due"][0]["has_drafts"] is False
