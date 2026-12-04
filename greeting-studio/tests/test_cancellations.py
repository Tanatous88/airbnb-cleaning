"""Cancelled bookings: detected by the calendar sync and hidden everywhere."""
import pytest
from fastapi.testclient import TestClient

from app import browser_assist, db, main, queue
from conftest import add_stay, day, set_template, unit_id


def _ics(*events):
    body = "".join(
        "BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:{ci}\r\nDTEND;VALUE=DATE:{co}\r\nSUMMARY:{s}\r\n"
        "DESCRIPTION:{d}\r\nEND:VEVENT\r\n".format(**e) for e in events)
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + body + "END:VCALENDAR\r\n"


def _res(ci, co, code):
    return {"ci": day(ci).replace("-", ""), "co": day(co).replace("-", ""), "s": "Reserved",
            "d": f"Reservation URL: https://www.airbnb.com/hosting/reservations/details/{code}"}


def _block(ci, co):
    return {"ci": day(ci).replace("-", ""), "co": day(co).replace("-", ""),
            "s": "Airbnb (Not available)", "d": ""}


@pytest.fixture
def feeds(conn, monkeypatch):
    """Serve fake feeds for The Bunkhouse; returns a dict to set the feed text."""
    served = {"bunk": _ics()}
    conn.execute("UPDATE units SET ics_url = 'https://example.test/bunk.ics' WHERE name = 'The Bunkhouse'")
    conn.commit()
    monkeypatch.setattr(queue, "_fetch", lambda url: served["bunk"])
    return served


def _stay(conn, sid):
    return conn.execute("SELECT * FROM stays WHERE id = ?", (sid,)).fetchone()


def test_booking_gone_from_airbnb_is_marked_cancelled(conn, feeds):
    # The real case: Catherine's booking was cancelled, Angie booked the same dates.
    catherine = add_stay(conn, "The Bunkhouse", "Catherine Ayton", -3, 0, code="HM5DQWAYNC")
    angie = add_stay(conn, "The Bunkhouse", "Angie Ostrowski", -3, 0, code="HM4WA9CYQ5")
    direct = add_stay(conn, "The Bunkhouse", "Keri & Dave Jordan", 6, 11)          # no code
    past = add_stay(conn, "The Bunkhouse", "Old Guest", -20, -18, code="HMOLD00001")
    feeds["bunk"] = _ics(_res(-3, 0, "HM4WA9CYQ5"), _block(6, 11))
    summary = queue.sync_calendars()
    assert summary["cancelled"] == 1
    assert _stay(conn, catherine)["cancelled_at"]
    for keep in (angie, direct, past):
        assert not _stay(conn, keep)["cancelled_at"]


def test_bad_download_cancels_nothing(conn, feeds):
    sid = add_stay(conn, "The Bunkhouse", "Pam Lee", 2, 4, code="HMKEEP0001")
    feeds["bunk"] = "<html>Service unavailable</html>"
    assert queue.sync_calendars()["cancelled"] == 0
    assert not _stay(conn, sid)["cancelled_at"]


def test_rebooked_reservation_is_restored(conn, feeds):
    sid = add_stay(conn, "The Bunkhouse", "Pam Lee", 2, 4, code="HMBACK0001")
    feeds["bunk"] = _ics(_block(10, 12))
    queue.sync_calendars()
    assert _stay(conn, sid)["cancelled_at"]
    feeds["bunk"] = _ics(_res(2, 4, "HMBACK0001"))
    summary = queue.sync_calendars()
    assert summary["restored"] == 1 and not _stay(conn, sid)["cancelled_at"]


def test_hosting_calendar_cancelled_status(conn, monkeypatch):
    sid = add_stay(conn, "The Cosmopolitan", "Joanne Smith", 13, 15, code="HMCFD83BWK")
    hosting = _ics({"ci": day(13).replace("-", ""), "co": day(15).replace("-", ""),
                    "s": "The Cosmopolitan — Joanne Smith",
                    "d": "Guest: Joanne Smith\\nListing: Modern 2BR Suite\\nConfirmation: HMCFD83BWK\\n"
                         "Status: Cancelled by guest"})
    db.set_setting(conn, "hosting_ics_url", "https://example.test/hosting.ics")
    conn.commit()
    monkeypatch.setattr(queue, "_fetch", lambda url: hosting)
    assert queue.sync_calendars()["cancelled"] == 1
    assert _stay(conn, sid)["cancelled_at"]


def test_cancelled_stays_are_hidden_everywhere(conn, monkeypatch):
    monkeypatch.setattr(queue, "sync_calendars", lambda: {"errors": []})
    monkeypatch.setattr(queue, "_notify", lambda summary: None)
    monkeypatch.setattr(browser_assist, "read_thread", lambda *a, **k: {"messages": [], "guest_name": ""})
    set_template(conn, "The Bunkhouse", "Hi {{guest_first_name}}! Door code: {{door_code}}.")
    gone_review = add_stay(conn, "The Bunkhouse", "Catherine Ayton", -3, 0, code="HMGONE0001")
    real_review = add_stay(conn, "The Bunkhouse", "Angie Ostrowski", -3, 0, code="HMREAL0001")
    gone_arrival = add_stay(conn, "The Bunkhouse", "Joanne Smith", 1, 3, code="HMGONE0002", phone="1111")
    c = TestClient(main.app)
    for sid in (gone_review, gone_arrival):
        assert c.post(f"/api/stays/{sid}/cancelled", json={"cancelled": True}).status_code == 200
    queue.build_queue_for_today()
    dash = c.get("/api/dashboard").json()
    assert [r["guest_name"] for r in dash["reviews_due"]] == ["Angie Ostrowski"]
    assert all(s["guest_name"] != "Joanne Smith" for s in dash["stays"])
    assert all(i["guest_name"] != "Joanne Smith" for i in c.get("/api/queue").json()["items"])
    assert main.auto_draft_reviews()["drafted"] == 0  # checkout is today; and the cancelled one never
    stays = {s["guest_name"]: s for s in c.get("/api/stays").json()}
    assert stays["Catherine Ayton"]["cancelled"] is True and stays["Angie Ostrowski"]["cancelled"] is False
    # restore brings it back
    c.post(f"/api/stays/{gone_review}/cancelled", json={"cancelled": False})
    names = [r["guest_name"] for r in c.get("/api/dashboard").json()["reviews_due"]]
    assert sorted(names) == ["Angie Ostrowski", "Catherine Ayton"]


def test_stay_filed_under_wrong_unit_is_not_cancelled_and_is_reported(conn, monkeypatch):
    """The real flip-flop: booking is on the Nook's calendar, stay filed under the Cosmopolitan."""
    conn.execute("UPDATE units SET ics_url = 'https://example.test/' || replace(name, ' ', '') "
                 "WHERE name IN ('The Cosmopolitan', 'The Midnight Nook')")
    conn.commit()
    sid = add_stay(conn, "The Cosmopolitan", "Guest (see Airbnb)", 13, 15, code="HMMIXUP001")
    served = {"https://example.test/TheCosmopolitan": _ics(_block(30, 31)),
              "https://example.test/TheMidnightNook": _ics(_res(13, 15, "HMMIXUP001"))}
    monkeypatch.setattr(queue, "_fetch", lambda url: served[url])
    for _ in range(3):  # stable across repeated syncs
        summary = queue.sync_calendars()
        assert summary["cancelled"] == 0 and summary["restored"] == 0
        assert not _stay(conn, sid)["cancelled_at"]
    assert any("filed under The Cosmopolitan but is on The Midnight Nook" in e
               for e in summary["errors"])


def test_previously_wrongly_cancelled_stay_comes_back(conn, monkeypatch):
    conn.execute("UPDATE units SET ics_url = 'https://example.test/' || replace(name, ' ', '') "
                 "WHERE name IN ('The Cosmopolitan', 'The Midnight Nook')")
    sid = add_stay(conn, "The Cosmopolitan", "Pam Lee", 13, 15, code="HMMIXUP002")
    conn.execute("UPDATE stays SET cancelled_at = '2026-11-28T23:32:00+00:00' WHERE id = ?", (sid,))
    conn.commit()
    served = {"https://example.test/TheCosmopolitan": _ics(_block(30, 31)),
              "https://example.test/TheMidnightNook": _ics(_res(13, 15, "HMMIXUP002"))}
    monkeypatch.setattr(queue, "_fetch", lambda url: served[url])
    summary = queue.sync_calendars()
    assert summary["restored"] == 1 and summary["cancelled"] == 0
    assert not _stay(conn, sid)["cancelled_at"]
