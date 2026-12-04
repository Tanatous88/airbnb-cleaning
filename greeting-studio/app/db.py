"""SQLite storage for Guest Greeting & Review Studio."""
import json
import os
import sqlite3
from datetime import datetime, timezone

DB_PATH = os.environ.get("GREETING_STUDIO_DB") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "greeting_studio.db"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS units (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    airbnb_listing_id TEXT UNIQUE,
    listing_title TEXT DEFAULT '',
    profile TEXT DEFAULT '',
    amenities TEXT DEFAULT '{}',          -- JSON: door code, wifi, parking, quirks...
    listing_description TEXT DEFAULT '',  -- pasted Airbnb listing description
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY,
    unit_id INTEGER NOT NULL REFERENCES units(id) ON DELETE CASCADE,
    guest_name TEXT DEFAULT '',
    stay_dates TEXT DEFAULT '',
    format TEXT DEFAULT 'text',
    raw_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS thread_messages (
    id INTEGER PRIMARY KEY,
    import_id INTEGER NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
    unit_id INTEGER NOT NULL REFERENCES units(id) ON DELETE CASCADE,
    sender TEXT NOT NULL,                 -- 'host' | 'guest'
    body TEXT NOT NULL,
    is_greeting INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS templates (
    id INTEGER PRIMARY KEY,
    unit_id INTEGER NOT NULL REFERENCES units(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    content TEXT NOT NULL,
    source TEXT DEFAULT 'manual',         -- 'synthesized' | 'bootstrap' | 'manual'
    note TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stays (
    id INTEGER PRIMARY KEY,
    unit_id INTEGER NOT NULL REFERENCES units(id) ON DELETE CASCADE,
    guest_name TEXT NOT NULL,
    checkin_date TEXT NOT NULL,           -- YYYY-MM-DD
    checkout_date TEXT NOT NULL,
    booking_message TEXT DEFAULT '',
    guest_messages TEXT DEFAULT '',       -- pasted messages from the stay (for reviews)
    status TEXT DEFAULT 'pending',        -- pending | drafted | reviewed | sent
    draft_greeting TEXT DEFAULT '',
    merge_values TEXT DEFAULT '{}',       -- JSON of merge-field values used in the draft
    confirmation_code TEXT DEFAULT '',    -- Airbnb reservation code (for deep link)
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sent_greetings (
    id INTEGER PRIMARY KEY,
    stay_id INTEGER NOT NULL REFERENCES stays(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    sent_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY,
    stay_id INTEGER NOT NULL REFERENCES stays(id) ON DELETE CASCADE,
    humor_level TEXT NOT NULL,            -- subtle | medium | full_whimsy
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_queue (
    id INTEGER PRIMARY KEY,
    stay_id INTEGER NOT NULL REFERENCES stays(id) ON DELETE CASCADE,
    unit_id INTEGER NOT NULL REFERENCES units(id) ON DELETE CASCADE,
    guest_name TEXT NOT NULL,
    checkin_date TEXT NOT NULL,
    message TEXT DEFAULT '',
    status TEXT DEFAULT 'ready',          -- ready | needs_setup | sent | failed
    error TEXT DEFAULT '',
    personalization_source TEXT DEFAULT '',  -- scraped | stored | none
    thread_ref TEXT DEFAULT '',           -- Airbnb confirmation code used for the thread
    created_at TEXT NOT NULL,
    sent_at TEXT DEFAULT ''
);
"""

DEFAULT_CORE_ITEMS = [
    {"key": "entry", "label": "Door code / entry instructions",
     "keywords": ["door code", "keypad", "lockbox", "entry", "front door", "smart lock", "unlock"],
     "merge_fields": ["door_code"]},
    {"key": "parking", "label": "Parking instructions",
     "keywords": ["park", "parking", "driveway", "street parking"], "merge_fields": []},
    {"key": "wifi", "label": "WiFi network & password",
     "keywords": ["wifi", "wi-fi", "network", "internet"], "merge_fields": ["wifi_password", "wifi_network"]},
    {"key": "checkin_time", "label": "Check-in time",
     "keywords": ["check-in", "check in", "checkin"], "merge_fields": ["checkin_time"]},
    {"key": "checkout", "label": "Checkout basics",
     "keywords": ["checkout", "check-out", "check out", "departure"], "merge_fields": ["checkout_time"]},
    {"key": "quirks", "label": "House quirks / special notes",
     "keywords": ["quirk", "note that", "please note", "thermostat", "heads up", "keep in mind"],
     "merge_fields": []},
    {"key": "contact", "label": "Contact info / how to reach us",
     "keywords": ["reach", "contact", "text me", "call", "message us", "questions"], "merge_fields": []},
]

SEED_UNITS = [
    {
        "name": "The Bunkhouse",
        "airbnb_listing_id": "766905045971023541",
        "listing_title": "The Bunkhouse",
        "profile": ("Rustic cabin next to the stables with mini Highland cattle, fainting goats, "
                    "and mini pigs. Guests can feed and interact with the animals. "
                    "Full kitchen, WiFi, smart TV."),
    },
    {
        "name": "Three Forks Garage",
        "airbnb_listing_id": "771277515503423456",
        "listing_title": "Three Forks Garage",
        "profile": "",
    },
    {
        "name": "The Midnight Nook",
        "airbnb_listing_id": "1609878324522289416",
        "listing_title": "The Midnight Nook",
        "profile": "",
    },
    {
        "name": "The Cosmopolitan",
        "airbnb_listing_id": "1610535426810066322",
        "listing_title": "The Cosmopolitan",
        "profile": "",
    },
    {
        "name": "The Studio",
        "airbnb_listing_id": "1502983207159805344",
        "listing_title": "The Studio",
        "profile": "",
    },
    {
        "name": "The Cottage",
        "airbnb_listing_id": "1745268151326412418",
        "listing_title": "Historic Cottage on Pioneer Hill",
        "profile": (
            "Historic Cottage on Pioneer Hill — 510 SE High Street, Pullman, WA 99163 "
            "(Pioneer Hill neighborhood, City of Pullman). 3 bedrooms / 2 bathrooms, entire home. "
            "Renovated 1930s home: full 6-month remodel blending historic charm with modern finishes. "
            "Bonus media room plus an entertainment/recreation area. Near WSU; guest demand follows "
            "WSU event cycles (game weekends, graduation, move-in). Newly listed — no completed stays "
            "or message history yet."
        ),
    },
]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


DEFAULT_LISTING_ALIASES = {
    "bunkhouse": "The Bunkhouse",
    "mini cows": "The Bunkhouse",
    "rustic retreat": "The Bunkhouse",
    "garage studio": "Three Forks Garage",
    "garage": "Three Forks Garage",
    "fun music": "The Studio",
    "karaoke": "The Studio",
    "midnight nook": "The Midnight Nook",
    "cosmopolitan": "The Cosmopolitan",
    "modern 2br": "The Cosmopolitan",
    "chef's kitchen": "The Cosmopolitan",
    "cottage": "The Cottage",
    "pioneer hill": "The Cottage",
}


DEFAULT_MIDSTAY_TEMPLATE = (
    "Hi {{guest_first_name}}, just checking in after your first night at {{unit_name}} — "
    "hope everything is comfortable! If anything isn't quite right, or you'd like a "
    "recommendation, just reply here and we'll take care of it.\n\n"
    "{{host_signature}}"
)


def init_db() -> None:
    conn = connect()
    conn.executescript(SCHEMA)
    # Lightweight migrations for DBs created before these columns existed
    try:
        conn.execute("ALTER TABLE units ADD COLUMN ics_url TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute("ALTER TABLE stays ADD COLUMN phone_last4 TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass
    for ddl in (
        "ALTER TABLE daily_queue ADD COLUMN personalization_source TEXT DEFAULT ''",
        # 'arrival' (day-of-arrival greeting) or 'midstay' (day-after check-in)
        "ALTER TABLE daily_queue ADD COLUMN kind TEXT DEFAULT 'arrival'",
        # When the host's review of the guest was posted on Airbnb ('' = not yet)
        "ALTER TABLE stays ADD COLUMN review_posted_at TEXT DEFAULT ''",
        # Links / phone numbers in a Claude draft that the host didn't write
        "ALTER TABLE daily_queue ADD COLUMN warning TEXT DEFAULT ''",
        "ALTER TABLE reviews ADD COLUMN warning TEXT DEFAULT ''",
        # When the calendar sync (or the host) found this booking cancelled
        "ALTER TABLE stays ADD COLUMN cancelled_at TEXT DEFAULT ''",
    ):
        try:
            conn.execute(ddl)
        except sqlite3.OperationalError:
            pass
    # Hard safety net: a confirmation code identifies one real reservation, so
    # two stay rows must never share one. This is a backstop behind
    # queue._upsert_stay's own matching logic, in case that logic ever misses
    # a case again (as it once did, producing duplicate rows for the same
    # booking). Skipped harmlessly if duplicate codes already exist in the
    # DB — run dedupe_stays.py to clear those, then this will take effect on
    # the next startup.
    try:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_stays_confirmation_code "
            "ON stays(confirmation_code) WHERE confirmation_code != ''"
        )
    except sqlite3.IntegrityError:
        pass
    # Same idea for daily_queue: one row per (stay, day). Multiple queue-build
    # triggers (the 7 AM cron, the startup catch-up thread, a "Rebuild queue
    # now" click) can race — each checking "does a row exist yet?" before any
    # has committed — and without this, each inserts its own row instead of
    # finding the others. Skipped harmlessly if duplicates already exist; run
    # dedupe_queue.py to clear those, then this takes effect next startup.
    try:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_daily_queue_stay_checkin "
            "ON daily_queue(stay_id, checkin_date)"
        )
    except sqlite3.IntegrityError:
        pass
    # Seed units (idempotent — keyed on airbnb_listing_id)
    for u in SEED_UNITS:
        existing = conn.execute(
            "SELECT id FROM units WHERE airbnb_listing_id = ?", (u["airbnb_listing_id"],)
        ).fetchone()
        if not existing:
            conn.execute(
                "INSERT INTO units (name, airbnb_listing_id, listing_title, profile, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (u["name"], u["airbnb_listing_id"], u["listing_title"], u["profile"], now()),
            )
    # Seed settings
    defaults = {
        "core_items": json.dumps(DEFAULT_CORE_ITEMS, indent=2),
        "host_signature": "— Your hosts",
        "anthropic_model": os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
        # Cheaper/faster model for the automated daily draft queue (runs
        # unattended every morning, indefinitely — this is where API cost
        # actually accumulates). Template synthesis, bootstrap, audit fixes,
        # and reviews stay on anthropic_model since those are click-triggered,
        # infrequent, and quality-sensitive.
        "queue_model": os.environ.get("ANTHROPIC_QUEUE_MODEL", "claude-haiku-4-5"),
        "default_checkin_time": "3:00 PM",
        "default_checkout_time": "11:00 AM",
        "hosting_ics_url": "",
        "listing_aliases": json.dumps(DEFAULT_LISTING_ALIASES, indent=2),
        "midstay_enabled": "1",
        "midstay_template": DEFAULT_MIDSTAY_TEMPLATE,
        "auto_reviews_enabled": "1",
        # Copy & paste mode: the host pastes messages into Airbnb themselves,
        # so the automated Send / fill-only buttons are hidden by default.
        "manual_mode": "1",
        # Welcome messages are drafted this many days before check-in
        # (0 = on arrival day). The host sends them the day before.
        "welcome_days_before": "1",
        # Morning Airbnb read runs in an off-screen window (see browser_assist).
        "hide_browser": "1",
        # Link used in welcome messages for stays over a weekend. Can be
        # switched to e.g. https://threeforksaccommodations.com/weekend once
        # the website redirects there.
        "weekend_guide_url": "https://claude.ai/artifact/Aufucypx6pj1QuMLKwd5xq",
        "summary_email_enabled": "0",
        "summary_email_to": "",
        # Optional override for the dashboard link in the summary email.
        "dashboard_link": "",
        # Home Assistant: the app POSTs the morning alert to a webhook on the
        # host's own Home Assistant, which pushes it to their phone.
        "ha_url": "",
        # Shown near the sign-off of every welcome message ({{socials}}).
        # The Instagram line only appears once a handle is set.
        "website_url": "threeforksaccommodations.com",
        "instagram_handle": "",
    }
    for k, v in defaults.items():
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))
    # The webhook id acts as the password for Home Assistant's webhook, so
    # each install gets its own random one (never a fixed value in the code).
    import secrets
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                 ("ha_webhook_id", "greeting-studio-" + secrets.token_urlsafe(16)))
    conn.commit()
    conn.close()


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_core_items(conn: sqlite3.Connection) -> list:
    try:
        return json.loads(get_setting(conn, "core_items", "[]"))
    except json.JSONDecodeError:
        return DEFAULT_CORE_ITEMS


def latest_template(conn: sqlite3.Connection, unit_id: int):
    return conn.execute(
        "SELECT * FROM templates WHERE unit_id = ? ORDER BY version DESC LIMIT 1", (unit_id,)
    ).fetchone()


def save_template(conn: sqlite3.Connection, unit_id: int, content: str,
                  source: str = "manual", note: str = "") -> int:
    prev = latest_template(conn, unit_id)
    version = (prev["version"] + 1) if prev else 1
    conn.execute(
        "INSERT INTO templates (unit_id, version, content, source, note, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (unit_id, version, content, source, note, now()),
    )
    return version
