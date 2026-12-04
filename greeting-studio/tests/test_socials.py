"""Website and Instagram lines near the sign-off of every welcome message."""
import glob
import os

from fastapi.testclient import TestClient

from app import db, main, queue, safety

TEMPLATES = sorted(glob.glob(os.path.join(os.path.dirname(queue.__file__), "..", "templates", "*.txt")))
BASE = {"guest_first_name": "Pam", "checkin_time": "3:00 PM", "door_code": "1234",
        "wifi_network": "Net", "wifi_password": "pw"}


def test_website_shows_by_default_instagram_only_when_set(conn):
    assert queue.socials_blurb(conn) == "🌐 See all six of our stays: threeforksaccommodations.com\n"
    db.set_setting(conn, "instagram_handle", "threeforksstays")
    conn.commit()
    assert queue.socials_blurb(conn).endswith("Instagram: @threeforksstays\n")
    db.set_setting(conn, "website_url", "")
    db.set_setting(conn, "instagram_handle", "")
    conn.commit()
    assert queue.socials_blurb(conn) == ""


def test_every_template_places_it_before_the_sign_off_with_clean_spacing(conn):
    socials = queue.socials_blurb(conn)
    for path in TEMPLATES:
        tpl = open(path, encoding="utf-8").read()
        weekday = queue.render_local(tpl, dict(BASE, weekend_guide="", socials=socials))
        assert "threeforksaccommodations.com\n\nSafe travels" in weekday, path
        assert "\n\n\n" not in weekday
        weekend = queue.render_local(tpl, dict(BASE, socials=socials,
                                               weekend_guide=queue._weekend_guide_blurb("2026-11-27", "2026-11-29")))
        assert weekend.index("Weekend on the Palouse") < weekend.index("threeforksaccommodations.com")
        nothing = queue.render_local(tpl, dict(BASE, weekend_guide="", socials=""))
        assert "{{" not in nothing and "\n\n\n" not in nothing, path


def test_own_links_are_not_flagged_by_the_draft_check(conn):
    db.set_setting(conn, "instagram_handle", "threeforksstays")
    conn.commit()
    tpl = open(TEMPLATES[0], encoding="utf-8").read()
    values = dict(BASE, weekend_guide="", socials=queue.socials_blurb(conn))
    draft = queue.render_local(tpl, values).replace("See all six of our stays:", "Our other stays:")
    assert safety.unexpected(draft, *queue.trusted_texts(conn, tpl, values)) == []


def test_settings_accept_and_clean_up_values(conn):
    c = TestClient(main.app)
    r = c.put("/api/settings", json={"website_url": "https://threeforksaccommodations.com/",
                                     "instagram_handle": "https://www.instagram.com/threeforksstays/"})
    assert r.status_code == 200
    s = c.get("/api/settings").json()
    assert s["website_url"] == "threeforksaccommodations.com"
    assert s["instagram_handle"] == "threeforksstays"
    assert c.put("/api/settings", json={"instagram_handle": "@three forks"}).status_code == 400
    assert c.put("/api/settings", json={"instagram_handle": "@Three_Forks.Stays"}).status_code == 200
