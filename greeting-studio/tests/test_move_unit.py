"""Moving a stay to another unit: allowed only when that unit's Airbnb
calendar, downloaded at the moment of the move, lists the booking."""
import pytest
from fastapi.testclient import TestClient

from app import db, main, queue
from conftest import add_stay, day, unit_id


def _feed(code):
    ci, co = day(5).replace("-", ""), day(7).replace("-", "")
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n"
            f"DTSTART;VALUE=DATE:{ci}\r\nDTEND;VALUE=DATE:{co}\r\nSUMMARY:Reserved\r\n"
            f"DESCRIPTION:Reservation URL: https://www.airbnb.com/hosting/reservations/details/{code}\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n")


@pytest.fixture
def garage_feed(conn, monkeypatch):
    """Three Forks Garage gets a feed; returns a dict to change what it serves."""
    served = {"text": _feed("HMMOVE0001"), "urls": []}
    conn.execute("UPDATE units SET ics_url = 'https://example.test/garage.ics' "
                 "WHERE name = 'Three Forks Garage'")
    conn.commit()

    def fetch(url):
        served["urls"].append(url)
        if isinstance(served["text"], Exception):
            raise served["text"]
        return served["text"]
    monkeypatch.setattr(queue, "_fetch", fetch)
    return served


def _move(conn, sid, unit="Three Forks Garage"):
    return TestClient(main.app).post(f"/api/stays/{sid}/unit",
                                     json={"unit_id": unit_id(conn, unit)})


def _unit_of(conn, sid):
    return conn.execute("SELECT unit_id FROM stays WHERE id = ?", (sid,)).fetchone()["unit_id"]


def test_moves_when_target_calendar_lists_the_booking(conn, garage_feed):
    sid = add_stay(conn, "The Bunkhouse", "Josh Martin", 5, 7, code="HMMOVE0001")
    r = _move(conn, sid)
    assert r.status_code == 200, r.text
    assert r.json()["unit_name"] == "Three Forks Garage"
    assert _unit_of(conn, sid) == unit_id(conn, "Three Forks Garage")
    assert garage_feed["urls"] == ["https://example.test/garage.ics"]  # checked live


def test_refused_when_booking_is_not_on_target_calendar(conn, garage_feed):
    garage_feed["text"] = _feed("HMOTHER001")
    sid = add_stay(conn, "The Bunkhouse", "Josh Martin", 5, 7, code="HMMOVE0001")
    r = _move(conn, sid)
    assert r.status_code == 400
    assert "isn't on Three Forks Garage's Airbnb calendar" in r.json()["detail"]
    assert _unit_of(conn, sid) == unit_id(conn, "The Bunkhouse")


def test_refused_without_a_confirmation_code(conn, garage_feed):
    sid = add_stay(conn, "The Bunkhouse", "Direct Guest", 5, 7)
    r = _move(conn, sid)
    assert r.status_code == 400 and "no Airbnb confirmation code" in r.json()["detail"]
    assert _unit_of(conn, sid) == unit_id(conn, "The Bunkhouse")
    assert garage_feed["urls"] == []


def test_refused_when_target_unit_has_no_feed(conn, monkeypatch):
    conn.execute("UPDATE units SET ics_url = '' WHERE name = 'Three Forks Garage'")
    conn.commit()
    monkeypatch.setattr(queue, "_fetch", lambda url: pytest.fail("should not download"))
    sid = add_stay(conn, "The Bunkhouse", "Josh Martin", 5, 7, code="HMMOVE0001")
    r = _move(conn, sid)
    assert r.status_code == 400 and "no Airbnb calendar feed" in r.json()["detail"]
    assert _unit_of(conn, sid) == unit_id(conn, "The Bunkhouse")


def test_refused_when_the_download_fails(conn, garage_feed):
    garage_feed["text"] = OSError("timed out")
    sid = add_stay(conn, "The Bunkhouse", "Josh Martin", 5, 7, code="HMMOVE0001")
    r = _move(conn, sid)
    assert r.status_code == 400 and "Couldn't download" in r.json()["detail"]
    assert _unit_of(conn, sid) == unit_id(conn, "The Bunkhouse")


def test_refused_when_already_under_that_unit(conn, garage_feed):
    sid = add_stay(conn, "Three Forks Garage", "Josh Martin", 5, 7, code="HMMOVE0001")
    r = _move(conn, sid)
    assert r.status_code == 400 and "already filed under" in r.json()["detail"]


def test_unsent_queue_cards_follow_the_stay(conn, garage_feed):
    sid = add_stay(conn, "The Bunkhouse", "Josh Martin", 5, 7, code="HMMOVE0001")
    bunk = unit_id(conn, "The Bunkhouse")
    for offset, status in ((-1, "ready"), (-2, "sent")):
        conn.execute("INSERT INTO daily_queue (stay_id, unit_id, guest_name, checkin_date, message, "
                     "status, created_at) VALUES (?, ?, 'Josh Martin', ?, 'hi', ?, ?)",
                     (sid, bunk, day(offset), status, db.now()))
    conn.commit()
    assert _move(conn, sid).status_code == 200
    rows = {r["status"]: r["unit_id"] for r in
            conn.execute("SELECT status, unit_id FROM daily_queue WHERE stay_id = ?", (sid,))}
    assert rows == {"ready": unit_id(conn, "Three Forks Garage"), "sent": bunk}
