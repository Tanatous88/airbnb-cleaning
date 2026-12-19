"""Read-only API for Three Forks HQ, behind a bearer token.

HQ (on pullmanplexpc) shows each booking's welcome message and review status
by calling these endpoints over the tailnet. Nothing here changes data or
talks to Airbnb: sending stays a click in this app's own page.

The token comes from GREETING_STUDIO_HQ_TOKEN (in .env). With no token set,
every /api/hq call answers 503, so the link is off until it is configured.
"""

import hmac
import os
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from . import db

router = APIRouter(prefix="/api/hq")

MAX_CODES = 200


def _configured_token() -> str:
    return os.environ.get("GREETING_STUDIO_HQ_TOKEN", "").strip()


def require_hq_token(authorization: str = Header(default="")) -> None:
    expected = _configured_token()
    if not expected:
        raise HTTPException(status_code=503, detail="HQ link is not set up")
    scheme, _, given = authorization.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        given.strip().encode(), expected.encode()
    ):
        raise HTTPException(status_code=401, detail="Bad or missing token")


def _review_window_days() -> int:
    from .main import REVIEW_WINDOW_DAYS  # imported late: main imports this module

    return REVIEW_WINDOW_DAYS


def _airbnb_url(code: str) -> str:
    from .main import reservation_url

    return reservation_url(code)


def _stay_out(conn, s, today: date) -> dict:
    code = (s["confirmation_code"] or "").strip()
    cancelled = bool((s["cancelled_at"] or "").strip())
    try:
        checkin = date.fromisoformat(s["checkin_date"][:10])
    except ValueError:
        checkin = None
    sent = conn.execute(
        "SELECT sent_at FROM sent_greetings WHERE stay_id = ? ORDER BY id DESC LIMIT 1",
        (s["id"],),
    ).fetchone()
    queue = conn.execute(
        "SELECT kind, status, error, warning, message, sent_at, checkin_date AS queued_for "
        "FROM daily_queue WHERE stay_id = ? ORDER BY id",
        (s["id"],),
    ).fetchall()
    drafts = conn.execute(
        "SELECT humor_level, content, warning, created_at FROM reviews WHERE stay_id = ? "
        "ORDER BY id DESC LIMIT 3",
        (s["id"],),
    ).fetchall()

    window = _review_window_days()
    review_days_left = None
    try:
        checkout = date.fromisoformat(s["checkout_date"][:10])
        since = (today - checkout).days
        if 0 <= since <= window:
            review_days_left = window - since
    except ValueError:
        pass

    greeting_sent_at = sent["sent_at"] if sent else ""
    if not greeting_sent_at:
        greeting_sent_at = next(
            (q["sent_at"] for q in queue if q["status"] == "sent" and q["sent_at"]), ""
        )
    return {
        "stay_id": s["id"],
        "code": code,
        "unit": s["unit_name"],
        "guest_name": s["guest_name"],
        "checkin": s["checkin_date"],
        "checkout": s["checkout_date"],
        "cancelled": cancelled,
        "greeting": {
            "status": s["status"],  # pending | drafted | reviewed | sent
            "draft": s["draft_greeting"] or "",
            "sent_at": greeting_sent_at,
            "due": (
                checkin is not None
                and not cancelled
                and s["status"] != "sent"
                and 0 <= (checkin - today).days <= 1
            ),
        },
        "queue": [dict(q) for q in queue],
        "review": {
            "posted_at": s["review_posted_at"] or "",
            "days_left": review_days_left,
            "drafts": [dict(d) for d in drafts],
        },
        "airbnb_url": _airbnb_url(code),
    }


_STAY_SQL = (
    "SELECT s.*, u.name AS unit_name FROM stays s JOIN units u ON u.id = s.unit_id "
)


@router.get("/stays", dependencies=[Depends(require_hq_token)])
def hq_stays(
    codes: str = Query(
        default="", description="Comma-separated Airbnb confirmation codes"
    ),
):
    wanted = [c.strip().upper() for c in codes.split(",") if c.strip()]
    if not wanted:
        raise HTTPException(status_code=400, detail="Give one or more codes")
    if len(wanted) > MAX_CODES:
        raise HTTPException(status_code=400, detail=f"At most {MAX_CODES} codes")
    conn = db.connect()
    try:
        marks = ",".join("?" * len(wanted))
        rows = conn.execute(
            _STAY_SQL
            + f"WHERE UPPER(s.confirmation_code) IN ({marks}) ORDER BY s.checkin_date, s.id",
            wanted,
        ).fetchall()
        today = date.today()
        # confirmation_code is UNIQUE in stays, so one row per code.
        return {"today": today.isoformat(), "stays": [_stay_out(conn, r, today) for r in rows]}
    finally:
        conn.close()


@router.get("/summary", dependencies=[Depends(require_hq_token)])
def hq_summary():
    conn = db.connect()
    try:
        today = date.today()
        q_rows = conn.execute(
            "SELECT q.kind, q.status, q.error, q.sent_at, q.guest_name, u.name AS unit_name, "
            "s.confirmation_code AS code, s.checkin_date AS arrival_date "
            "FROM daily_queue q JOIN units u ON u.id = q.unit_id "
            "LEFT JOIN stays s ON s.id = q.stay_id "
            "WHERE q.checkin_date = ? AND (s.id IS NULL OR COALESCE(s.cancelled_at, '') = '') "
            "ORDER BY s.checkin_date, u.name",
            (today.isoformat(),),
        ).fetchall()
        window = _review_window_days()
        r_rows = conn.execute(
            "SELECT s.id, s.guest_name, s.confirmation_code AS code, s.checkout_date, u.name AS unit_name, "
            "(SELECT COUNT(*) FROM reviews r WHERE r.stay_id = s.id) AS draft_count "
            "FROM stays s JOIN units u ON u.id = s.unit_id "
            "WHERE substr(s.checkout_date, 1, 10) >= ? AND substr(s.checkout_date, 1, 10) <= ? "
            "AND COALESCE(s.review_posted_at, '') = '' AND COALESCE(s.cancelled_at, '') = '' "
            "ORDER BY s.checkout_date",
            ((today - timedelta(days=window)).isoformat(), today.isoformat()),
        ).fetchall()
        return {
            "today": today.isoformat(),
            "queue": [dict(r) for r in q_rows],
            "reviews_due": [
                {
                    "stay_id": r["id"],
                    "code": r["code"] or "",
                    "guest_name": r["guest_name"],
                    "unit": r["unit_name"],
                    "checkout": r["checkout_date"],
                    "days_left": window
                    - (today - date.fromisoformat(r["checkout_date"][:10])).days,
                    "has_drafts": r["draft_count"] > 0,
                }
                for r in r_rows
            ],
            "manual_mode": db.get_setting(conn, "manual_mode", "1") == "1",
            "session_expired": db.get_setting(conn, "airbnb_session_expired", "")
            == "1",
            "last_run": db.get_setting(conn, "queue_last_run", ""),
        }
    finally:
        conn.close()
