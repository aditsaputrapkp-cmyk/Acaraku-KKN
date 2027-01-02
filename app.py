import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import bcrypt
from flask import Flask, abort, g, jsonify, request, send_file, send_from_directory

from exports import rundown_document, timeline_document

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "instance" / "acarakukkn.sqlite3"
DAYS = ("2027-01-10", "2027-01-25")
SCHEDULE_VERSION = "4"
ROLES = {"admin", "acara", "pj"}
COLORS = {"tanah", "rambut", "bahaya", "info", "emas", "daun"}
COOKIE = "acarakku_session"
SESSION_AGE = 7 * 86400
USER_FIELDS = "id,name,username,role,active,temporary"
COLLECTIONS = {"prokers", "events", "slots", "items", "notes"}


class Validation(Exception):
    def __init__(self, message, fields=None, status=422):
        self.message = message
        self.fields = fields or {}
        self.status = status


def connect(path):
    db = sqlite3.connect(path, timeout=8)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    schema = (ROOT / "schema.sql").read_text(encoding="utf-8")
    db = connect(path)
    try:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(schema)
        definition = db.execute("SELECT sql FROM sqlite_master WHERE name='users'").fetchone()[0]
        if "'pj'" not in definition:
            migrate_user_roles(db, schema.split(";", 1)[0])
    finally:
        db.close()


def migrate_user_roles(db, create_users):
    # Keep existing foreign keys pointed at users while replacing its role constraint.
    db.execute("PRAGMA foreign_keys = OFF")
    db.execute("PRAGMA legacy_alter_table = ON")
    with transaction(db):
        definition = db.execute("SELECT sql FROM sqlite_master WHERE name='users'").fetchone()[0]
        if "'pj'" in definition:
            return
        db.execute("ALTER TABLE users RENAME TO users_old")
        db.execute(create_users)
        columns = 'id,name,username,password,role,active,"temporary"'
        db.execute(f"INSERT INTO users ({columns}) SELECT {columns} FROM users_old")
        sequence = db.execute("SELECT seq FROM sqlite_sequence WHERE name='users_old'").fetchone()
        if sequence:
            db.execute("DELETE FROM sqlite_sequence WHERE name='users'")
            db.execute("INSERT INTO sqlite_sequence (name,seq) VALUES ('users',?)", (sequence[0],))
        db.execute("DROP TABLE users_old")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("Migrasi peran akun melanggar referensi database.")


def now():
    return int(time.time())


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password_hash(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12))


def configured_temporary_password():
    password = os.environ.get("ACARAKU_TEMP_PASSWORD")
    if password and (len(password) < 8 or len(password.encode()) > 72):
        raise ValueError("ACARAKU_TEMP_PASSWORD harus berisi minimal 8 karakter dan maksimal 72 byte.")
    return password or None


def reset_temporary_accounts(db, password, actor):
    with transaction(db):
        accounts = db.execute(
            'SELECT id, name, password FROM users WHERE "temporary"=1 AND role IN (\'admin\', \'acara\', \'pj\')'
        ).fetchall()
        changed = 0
        for account in accounts:
            if verify_password(password, account["password"]):
                continue
            identifier = account["id"]
            update(db, "users", identifier, {"password": password_hash(password)})
            db.execute("DELETE FROM sessions WHERE user_id=?", (identifier,))
            audit(db, "users", identifier, "Reset password", account["name"], actor)
            changed += 1
    return changed


def audit(db, entity, identifier, action, label, actor=None):
    db.execute(
        "INSERT INTO audit(actor_id,entity,entity_id,label,action,time) VALUES (?,?,?,?,?,?)",
        (actor, entity, identifier, label, action, now()),
    )


def insert(db, table, values):
    columns = ",".join(f'"{key}"' for key in values)
    placeholders = ",".join("?" for _ in values)
    return db.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", tuple(values.values())
    ).lastrowid


def update(db, table, identifier, values):
    assignments = ",".join(f'"{key}"=?' for key in values)
    db.execute(
        f"UPDATE {table} SET {assignments} WHERE id=?", (*values.values(), identifier)
    )


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def schedule_data(filename):
    return json.loads((ROOT / "data" / filename).read_text(encoding="utf-8"))


def event_values(record, prokers):
    values = {key: value for key, value in record.items() if key not in {"slots", "proker"}}
    return dict(values, proker_id=prokers.get(record.get("proker")))


def import_schedule(db, seed):
    prokers = {}
    for record in seed["prokers"]:
        key = record["key"]
        values = {key: record[key] for key in ("name", "color", "pj", "place")}
        prokers[key] = insert(db, "prokers", values)
        audit(db, "prokers", prokers[key], "Impor", record["name"])
    for record in seed["events"]:
        event_id = insert(db, "events", event_values(record, prokers))
        audit(db, "events", event_id, "Impor", record["name"])
        for slot in record.get("slots", []):
            slot_id = insert(db, "slots", dict(slot, event_id=event_id))
            audit(db, "slots", slot_id, "Impor", slot["name"])
    insert(db, "metadata", {"key": "schedule", "value": SCHEDULE_VERSION})


def add_schedule_slots(db, event_id, slots):
    if not slots:
        return
    columns = ("name", "start", "end", "objective", "steps", "supplies", "pj", "backup")
    row = "(" + ",".join("?" for _ in range(len(columns) + 1)) + ")"
    values = ",".join(row for _ in slots)
    parameters = tuple(value for slot in slots for value in (event_id, *(slot[key] for key in columns)))
    db.execute(f"INSERT INTO slots (event_id,{','.join(columns)}) VALUES {values}", parameters)


def revise_schedule(db, seed):
    revision = schedule_data("revisi-jadwal-2027-01.json")
    events = {(row["day"], row["name"]): row for row in db.execute("SELECT * FROM events")}
    targets = {(row["day"], row["name"]): row for row in revision["targets"]}
    proker_ids = {row["name"]: row["id"] for row in db.execute("SELECT id,name FROM prokers")}
    prokers = {row["key"]: proker_ids.get(row["name"]) for row in seed["prokers"]}
    for change in revision["events"]:
        event = events.get(tuple(change["match"]))
        target_key = tuple(change["target"])
        if event is None or (target_key in events and target_key != tuple(change["match"])):
            continue
        target = targets[target_key]
        fields = {key: target[key] for key, old in change["before"].items() if event[key] == old}
        timing_fields = {"day", "start", "end"} & change["before"].keys()
        existing_slots = {}
        if timing_fields or change["slots"] or change["added_slots"]:
            existing_slots = {row["name"]: row for row in db.execute("SELECT * FROM slots WHERE event_id=?", (event["id"],))}
        if timing_fields and (not timing_fields <= fields.keys() or any(
            slot["start"] < target["start"] or slot["end"] > target["end"] for slot in existing_slots.values()
        )):
            continue
        updated_slots = False
        if fields:
            update(db, "events", event["id"], fields)
        slots = {slot["name"]: slot for slot in target.get("slots", [])}
        replacing = {slot["name"]: slot["before"] for slot in change["slots"]}
        adding = [slots[name] for name in change["added_slots"] if name not in existing_slots]
        if (replacing or adding) and all(name in existing_slots and all(existing_slots[name][key] == value
                for key, value in before.items()) for name, before in replacing.items()):
            revised = [dict(current) for name, current in existing_slots.items() if name not in replacing]
            revised.extend(slots[name] for name in replacing)
            revised.extend(adding)
            revised.sort(key=lambda slot: slot["start"])
            start, end = fields.get("start", event["start"]), fields.get("end", event["end"])
            if (all(start <= slot["start"] < slot["end"] <= end for slot in revised)
                    and all(left["end"] <= right["start"] for left, right in zip(revised, revised[1:]))):
                for name, before in replacing.items():
                    update(db, "slots", existing_slots[name]["id"], {key: slots[name][key] for key in before})
                add_schedule_slots(db, event["id"], adding)
                updated_slots = True
        if fields or updated_slots:
            audit(db, "events", event["id"], "Pembaruan jadwal", fields.get("name", event["name"]))

    for key in map(tuple, revision["added"]):
        if key in events:
            continue
        target = targets[key]
        identifier = insert(db, "events", event_values(target, prokers))
        add_schedule_slots(db, identifier, target.get("slots", []))
        audit(db, "events", identifier, "Pembaruan jadwal", target["name"])
    db.execute("UPDATE metadata SET value='2' WHERE key='schedule'")


def revise_timeline(db, seed, version):
    revision = schedule_data(f"revisi-jadwal-2027-01-v{version}.json")
    events = {(row["day"], row["name"]): row for row in db.execute("SELECT * FROM events")}
    targets = {(row["day"], row["name"]): row
               for row in (*seed["events"], *revision.get("previous_targets", []))}
    program_ids = {row["name"]: row["id"] for row in db.execute("SELECT id,name FROM prokers")}
    programs = {row["key"]: program_ids.get(row["name"]) for row in seed["prokers"]}
    slots = {}
    for slot in db.execute("SELECT id,event_id,name,start,end FROM slots"):
        slots.setdefault(slot["event_id"], []).append(slot)
    audit_rows = []

    for change in revision["events"]:
        source_key, target_key = tuple(change["match"]), tuple(change["target"])
        event = events.get(source_key)
        if event is None or (target_key in events and source_key != target_key):
            continue
        target = event_values(targets[target_key], programs)
        previous = dict(change["before"])
        if "proker" in previous:
            previous["proker_id"] = programs.get(previous.pop("proker"))
        fields = {key: target[key] for key, old in previous.items() if event[key] == old}
        schedule_fields = {"day", "start", "end", "shift"} & previous.keys()
        start, end = fields.get("start", event["start"]), fields.get("end", event["end"])
        if (not schedule_fields <= fields.keys() or end <= start or any(
                slot["start"] < start or slot["end"] > end for slot in slots.get(event["id"], []))):
            continue
        if fields:
            update(db, "events", event["id"], fields)
            audit_rows.append((event["id"], fields.get("name", event["name"]), "Pembaruan jadwal"))

    transfers = {tuple(item["target"]): tuple(item["source"]) for item in revision.get("transfer", [])}
    for key in map(tuple, revision.get("added", [])):
        if key in events:
            continue
        target = targets[key]
        identifier = insert(db, "events", event_values(target, programs))
        original = events.get(transfers.get(key))
        target_slots = target.get("slots", [])
        if original:
            names = {slot["name"] for slot in target_slots}
            for slot in slots.get(original["id"], []):
                if slot["name"] in names and target["start"] <= slot["start"] < slot["end"] <= target["end"]:
                    update(db, "slots", slot["id"], {"event_id": identifier})
        else:
            add_schedule_slots(db, identifier, target_slots)
        audit_rows.append((identifier, target["name"], "Pembaruan jadwal"))

    for obsolete in revision.get("retired", []):
        event = events.get((obsolete["day"], obsolete["name"]))
        if (event is None or event["assignee_id"] or event["ready"] or event["running_id"] or event["next_at"]
                or any(event[key] != value for key, value in event_values(obsolete, programs).items())):
            continue
        removed = db.execute("""DELETE FROM events WHERE id=?
            AND NOT EXISTS (SELECT 1 FROM slots WHERE event_id=events.id)
            AND NOT EXISTS (SELECT 1 FROM items WHERE event_id=events.id)
            AND NOT EXISTS (SELECT 1 FROM notes WHERE event_id=events.id) RETURNING id""", (event["id"],)).fetchone()
        if removed:
            audit_rows.append((event["id"], event["name"], "Dihapus dari timeline terbaru"))

    if audit_rows:
        values = ",".join("('events',?,?,?,?)" for _ in audit_rows)
        timestamp = now()
        parameters = tuple(value for entry in audit_rows for value in (*entry, timestamp))
        db.execute(f"INSERT INTO audit (entity,entity_id,label,action,time) VALUES {values}", parameters)
    db.execute("UPDATE metadata SET value=? WHERE key='schedule'", (version,))


def ensure_schedule(db):
    version = db.execute("SELECT value FROM metadata WHERE key='schedule'").fetchone()
    if version is None:
        import_schedule(db, schedule_data("jadwal.json"))
    elif version["value"] in {"1", "2", "3"}:
        seed = schedule_data("jadwal.json")
        if version["value"] == "1":
            revise_schedule(db, seed)
        if version["value"] in {"1", "2"}:
            revise_timeline(db, seed, "3")
        revise_timeline(db, seed, "4")


def seed_database(path, demo=False, admin_name=None, username=None):
    initial_password = configured_temporary_password()
    init_db(path)
    credentials = []
    with closing(connect(path)) as db, transaction(db):
        ensure_schedule(db)
        accounts = [
            ("Admin Demo", "admin.demo", "admin"),
            ("Anak Acara Demo", "acara.demo", "acara"),
        ] if demo else [(admin_name, username, "admin")]
        if not demo and db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return credentials
        if not demo and (not admin_name or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,31}", username or "")):
            raise ValueError("Isi nama admin dan username 3–32 karakter.")
        for name, account, role in accounts:
            if db.execute("SELECT 1 FROM users WHERE username=?", (account,)).fetchone():
                continue
            password = initial_password or secrets.token_urlsafe(14)
            identifier = insert(db, "users", {
                "name": name, "username": account, "password": password_hash(password), "role": role,
            })
            audit(db, "users", identifier, "Buat akun awal", name)
            credentials.append((account, password, role))
    return credentials


def backup_database(source_path, destination):
    source_path = Path(source_path).resolve()
    destination = Path(destination).resolve()
    if not source_path.is_file():
        raise ValueError("Database AcaraKu belum tersedia.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(f"{source_path.as_uri()}?mode=ro", uri=True)) as source:
        if not source.execute("SELECT 1 FROM metadata WHERE key='schedule'").fetchone():
            raise ValueError("Jadwal awal belum tersedia di database ini.")
        descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        try:
            with closing(sqlite3.connect(destination)) as target:
                source.backup(target)
                target.execute("PRAGMA journal_mode = DELETE")
                with target:
                    target.execute("DELETE FROM sessions")
                    target.execute("DELETE FROM attempts")
                target.execute("VACUUM")
        except BaseException:
            destination.unlink(missing_ok=True)
            raise


def require_text(data, key, fields, label, required=False, limit=2000):
    raw = data.get(key, "")
    if not isinstance(raw, str):
        fields[key] = f"{label} harus berupa teks."
        return ""
    value = raw.strip()
    if required and not value:
        fields[key] = f"{label} wajib diisi."
    elif len(value) > limit:
        fields[key] = f"{label} maksimal {limit} karakter."
    return value


def minutes(value, key, fields):
    if isinstance(value, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        hour, minute = map(int, value.split(":"))
        return hour * 60 + minute
    fields[key] = "Isi jam dengan format yang valid."
    return 0


def times(data, fields):
    start = minutes(data.get("start"), "start", fields)
    end = minutes(data.get("end"), "end", fields)
    if "start" not in fields and "end" not in fields and end <= start:
        fields["end"] = "Jam selesai harus setelah jam mulai."
    return {"start": start, "end": end}


def validate_day(raw, fields):
    try:
        value = date.fromisoformat(raw).isoformat()
        if not DAYS[0] <= value <= DAYS[1]:
            raise ValueError()
        return value
    except (ValueError, TypeError):
        fields["day"] = "Pilih tanggal antara 10 dan 25 Januari 2027."
        return ""


def reference(db, data, key, table, fields, required=False):
    raw = data.get(key)
    if raw in ("", None) and not required:
        return None
    try:
        if isinstance(raw, bool) or not re.fullmatch(r"[0-9]+", str(raw)):
            raise ValueError()
        value = int(raw)
        if value > 2**63 - 1 or not db.execute(f"SELECT id FROM {table} WHERE id=?", (value,)).fetchone():
            raise ValueError()
        return value
    except (ValueError, TypeError):
        fields[key] = {
            "event_id": "Pilih kegiatan yang tersedia.",
            "proker_id": "Pilih proker yang tersedia.",
            "assignee_id": "Pilih akun PJ yang tersedia.",
        }[key]
        return None


def flag(data, key, fields):
    raw = data.get(key, False)
    if not isinstance(raw, bool):
        fields[key] = "Pilih status yang valid."
    return int(raw is True)


def validate(db, table, data):
    fields = {}
    values = {}
    if table != "notes":
        values["name"] = require_text(data, "name", fields, {
            "prokers": "Nama proker", "events": "Nama kegiatan",
            "slots": "Nama sesi", "items": "Nama barang",
        }[table], True, 160)
        values["pj"] = require_text(data, "pj", fields, "PJ", limit=120)
        values["assignee_id"] = reference(db, data, "assignee_id", "users", fields)
    if table in {"events", "prokers"}:
        values["place"] = require_text(data, "place", fields, "Tempat", limit=180)
    if table in {"events", "slots"}:
        values.update(times(data, fields))
    if table in {"slots", "items", "notes"}:
        values["event_id"] = reference(db, data, "event_id", "events", fields, True)
    if table == "prokers":
        color = data.get("color", "daun")
        if not isinstance(color, str) or color not in COLORS:
            fields["color"] = "Pilih warna proker."
        values["color"] = color
    elif table == "events":
        values["day"] = validate_day(data.get("day"), fields)
        values["proker_id"] = reference(db, data, "proker_id", "prokers", fields)
        values["details"] = require_text(data, "details", fields, "Keterangan")
        values["ready"] = flag(data, "ready", fields)
        values["shift"] = data.get("shift", "")
        if values["shift"] not in ("Pagi", "Sore"):
            fields["shift"] = "Pilih shift Pagi atau Sore."
    elif table == "slots":
        for key, label in (("objective", "Tujuan"), ("steps", "Langkah-langkah"),
                           ("supplies", "Perlengkapan"), ("backup", "Catatan cadangan")):
            values[key] = require_text(data, key, fields, label, limit=5000)
    elif table == "items":
        values["quantity"] = require_text(data, "quantity", fields, "Jumlah", limit=80)
        values["ready"] = flag(data, "ready", fields)
    elif table == "notes":
        for key, label in (("obstacle", "Kendala"), ("change", "Perubahan jadwal/tempat"),
                           ("report", "Catatan laporan")):
            values[key] = require_text(data, key, fields, label)
        if not any(values[key] for key in ("obstacle", "change", "report")):
            fields["obstacle"] = "Isi setidaknya satu bagian catatan."
    if fields:
        raise Validation("Periksa kembali isian formulir.", fields)
    return values


def password_field(data, key="password"):
    password = data.get(key)
    if not isinstance(password, str) or not 8 <= len(password) or len(password.encode()) > 72:
        raise Validation("Periksa kembali password.", {key: "Password minimal 8 karakter dan maksimal 72 byte."})
    return password


def verify_password(password, encoded):
    return isinstance(password, str) and len(password.encode()) <= 72 and bcrypt.checkpw(password.encode(), encoded)


def create_app(config=None, *, database_connector=None):
    initial_password = configured_temporary_password()
    block_specs = schedule_data("jadwal.json").get("timeline_blocks", [])
    app = Flask(__name__, static_folder="static")
    app.config.from_mapping(
        DATABASE=os.environ.get("ACARAKU_DB", str(DEFAULT_DB)),
        COOKIE_SECURE=os.environ.get("ACARAKU_HTTPS") == "1",
        MAX_CONTENT_LENGTH=65536,
    )
    app.config.update(config or {})
    schedule_checked = database_connector is None
    if database_connector is None:
        init_db(app.config["DATABASE"])
        with closing(connect(app.config["DATABASE"])) as db, transaction(db):
            ensure_schedule(db)

        def database_connector():
            return connect(app.config["DATABASE"])
    dummy_hash = password_hash(secrets.token_urlsafe(18))

    @app.before_request
    def prepare():
        nonlocal schedule_checked
        if not request.path.startswith("/api/"):
            return
        g.db = database_connector()
        if not schedule_checked:
            version = g.db.execute("SELECT value FROM metadata WHERE key='schedule'").fetchone()
            if version is None or version["value"] != SCHEDULE_VERSION:
                with transaction(g.db):
                    ensure_schedule(g.db)
            schedule_checked = True
        if request.method in {"GET", "HEAD"} and request.endpoint in {"public_overview", "export_schedule"}:
            return
        g.user = None
        g.token = request.cookies.get(COOKIE, "")
        if g.token:
            g.user = g.db.execute(
                """SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id
                   WHERE s.digest=? AND s.expires>? AND u.active=1 AND u.role!='anggota'""",
                (digest(g.token), now()),
            ).fetchone()
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("X-Acaraku-Request") != "1":
                abort(403)
            if not request.is_json:
                raise Validation("Kirim data dalam format JSON.", status=415)
            g.data = request.get_json()
            if not isinstance(g.data, dict):
                raise Validation("Format data formulir tidak valid.")
        if request.path == "/api/login":
            return
        if g.user is None:
            abort(401)
        if g.user["temporary"] and request.path not in {"/api/me", "/api/logout", "/api/password"}:
            raise Validation("Ganti password sementara untuk melanjutkan.", status=403)

    @app.teardown_request
    def close_db(_error):
        if hasattr(g, "db"):
            g.db.close()

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; "
            "img-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
        )
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(Validation)
    def invalid(error):
        return jsonify(error=error.message, fields=error.fields), error.status

    @app.errorhandler(sqlite3.IntegrityError)
    def conflict(_error):
        return jsonify(error="Data bentrok dengan catatan yang sudah ada. Muat ulang dan coba lagi."), 409

    @app.errorhandler(sqlite3.OperationalError)
    def unavailable(error):
        app.logger.error("SQLite: %s", error)
        return jsonify(error="Penyimpanan sedang tidak tersedia. Coba lagi."), 503

    messages = {
        400: "Permintaan tidak valid.", 401: "Masuk untuk melanjutkan.",
        403: "Akun ini tidak punya akses untuk tindakan tersebut.",
        404: "Data yang dicari tidak ditemukan.", 405: "Tindakan ini tidak tersedia.",
        413: "Ukuran formulir terlalu besar.",
    }
    for code, message in messages.items():
        app.register_error_handler(code, lambda _error, m=message, c=code: (jsonify(error=m), c))

    def public(user):
        return {key: user[key] for key in USER_FIELDS.split(",")}

    def user_response(user):
        token = secrets.token_urlsafe(32)
        g.db.execute("DELETE FROM sessions WHERE expires<=?", (now(),))
        g.db.execute("INSERT INTO sessions VALUES (?,?,?)", (digest(token), user["id"], now() + SESSION_AGE))
        response = jsonify(user=public(user))
        response.set_cookie(COOKIE, token, max_age=SESSION_AGE, secure=app.config["COOKIE_SECURE"],
                            httponly=True, samesite="Lax", path="/")
        return response

    def role(*allowed):
        if g.user["role"] not in allowed:
            abort(403)

    def row(table, identifier):
        result = g.db.execute(f"SELECT * FROM {table} WHERE id=?", (identifier,)).fetchone()
        if result is None:
            abort(404)
        return result

    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    @app.get("/sw.js")
    def service_worker():
        return send_from_directory(app.static_folder, "sw.js", mimetype="text/javascript", max_age=0)

    @app.get("/healthz")
    def health():
        with closing(database_connector()) as db:
            if not db.execute("SELECT 1 FROM metadata WHERE key='schedule'").fetchone():
                abort(503)
        return jsonify(status="ok")

    @app.get("/api/me")
    def me():
        return jsonify(user=public(g.user))

    @app.post("/api/login")
    def login():
        username = g.data.get("username")
        username = username.strip().lower()[:100] if isinstance(username, str) else ""
        address = request.remote_addr or ""
        with transaction(g.db):
            g.db.execute("DELETE FROM attempts WHERE attempted<?", (now() - 900,))
            count = g.db.execute(
                "SELECT count(*) FROM attempts WHERE username=? OR address=?", (username, address)
            ).fetchone()[0]
            if count >= 12:
                return jsonify(error="Terlalu banyak percobaan. Coba lagi dalam 15 menit."), 429
            user = g.db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
            correct = verify_password(g.data.get("password"), user["password"] if user else dummy_hash)
            if not user or not user["active"] or not correct:
                g.db.execute("INSERT INTO attempts VALUES (?,?,?)", (username, address, now()))
                return jsonify(error="Username atau password tidak sesuai."), 401
            g.db.execute("DELETE FROM attempts WHERE username=? AND address=?", (username, address))
            if user["role"] not in ROLES:
                return jsonify(error="Jadwal bisa dibuka lewat tombol Lihat Jadwal."), 403
            return user_response(user)

    @app.post("/api/logout")
    def logout():
        with transaction(g.db):
            g.db.execute("DELETE FROM sessions WHERE digest=?", (digest(g.token),))
        response = jsonify(ok=True)
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="Lax",
                               secure=app.config["COOKIE_SECURE"])
        return response

    @app.post("/api/password")
    def change_password():
        password = password_field(g.data)
        if g.data.get("confirmation") != password:
            raise Validation("Konfirmasi password berbeda.", {"confirmation": "Ulangi password baru yang sama."})
        with transaction(g.db):
            user = row("users", g.user["id"])
            if not verify_password(g.data.get("current"), user["password"]):
                raise Validation("Password saat ini tidak sesuai.", {"current": "Periksa password saat ini."})
            if verify_password(password, user["password"]):
                raise Validation("Buat password yang berbeda.", {"password": "Gunakan password baru."})
            update(g.db, "users", user["id"], {"password": password_hash(password), "temporary": 0})
            g.db.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
            audit(g.db, "users", user["id"], "Ganti password", user["name"], user["id"])
            return user_response(row("users", user["id"]))

    @app.get("/api/overview")
    def overview():
        results = {}
        for table in sorted(COLLECTIONS):
            results[table] = [dict(item) for item in g.db.execute(
                f"""SELECT t.*, a.time AS modified, COALESCE(u.name,'Impor jadwal') AS editor
                    FROM {table} t LEFT JOIN audit a ON a.id=(
                        SELECT id FROM audit WHERE entity=? AND entity_id=t.id ORDER BY id DESC LIMIT 1
                    ) LEFT JOIN users u ON u.id=a.actor_id ORDER BY t.id""", (table,)
            )]
        accounts = [dict(u) for u in g.db.execute(
            "SELECT id,name,CASE WHEN role='anggota' THEN 0 ELSE active END AS active FROM users ORDER BY name"
        )]
        return jsonify(**results, people=accounts, timeline_blocks=timeline_blocks(results["events"]))

    def timeline_blocks(events):
        blocks = []
        for spec in block_specs:
            group = [event for event in events if event["day"] == spec["day"] and event["name"] in spec["names"]]
            if (len(group) == len(spec["names"]) and {event["name"] for event in group} == set(spec["names"])
                    and all(spec["start"] <= event["start"] < event["end"] <= spec["end"] for event in group)):
                blocks.append(dict(start=spec["start"], end=spec["end"], event_ids=[event["id"] for event in group]))
        return blocks

    def public_schedule():
        columns = {
            "prokers": "t.id,t.name,t.place,t.color",
            "events": "t.id,t.proker_id,t.name,t.day,t.start,t.end,t.shift,t.place,t.details,t.ready",
            "slots": "t.id,t.event_id,t.name,t.start,t.end,t.objective,t.steps,t.supplies,t.backup",
            "items": "t.id,t.event_id,t.name,t.quantity,t.ready",
        }
        results = {}
        for table, fields in columns.items():
            records = g.db.execute(
                f"""SELECT {fields},t.pj,u.name AS assigned_name FROM {table} t
                    LEFT JOIN users u ON u.id=t.assignee_id ORDER BY t.id"""
            )
            results[table] = []
            for row in records:
                record = dict(row)
                record["pj"] = " · ".join(filter(None, (record["pj"], record.pop("assigned_name"))))
                results[table].append(record)
        return results

    @app.get("/api/public/overview")
    def public_overview():
        schedule = public_schedule()
        return jsonify(**schedule, people=[], notes=[], timeline_blocks=timeline_blocks(schedule["events"]))

    @app.get("/api/public/export/<file_format>/timeline")
    @app.get("/api/public/export/<file_format>/rundown/<int:event_id>")
    def export_schedule(file_format, event_id=None):
        mimetypes = {"pdf": "application/pdf", "csv": "text/csv"}
        if file_format not in mimetypes:
            abort(404)
        schedule = public_schedule()
        prokers = {program["id"]: program for program in schedule["prokers"]}
        events = sorted(schedule["events"], key=lambda event: (event["day"], event["start"], event["id"]))
        if event_id is None:
            blocks = timeline_blocks(events)
            week, program = request.args.get("week", ""), request.args.get("proker", "")
            if week not in {"", "0", "1", "2", "3"} or (program and program not in {str(key) for key in prokers}):
                raise Validation("Filter unduhan tidak valid.")
            if week == "0":
                events = [event for event in events if event["day"] == DAYS[0]]
            elif week:
                start = date.fromisoformat(DAYS[0]) + timedelta(days=1, weeks=int(week) - 1)
                lower, upper = start.isoformat(), (start + timedelta(weeks=1)).isoformat()
                events = [event for event in events if lower <= event["day"] < upper]
            if program:
                events = [event for event in events if str(event["proker_id"]) == program]
            output = timeline_document(file_format, events, prokers, blocks)
            filename = f"timeline-kkn.{file_format}"
        else:
            event = next((record for record in events if record["id"] == event_id), None)
            if event is None:
                abort(404)
            slots = sorted((slot for slot in schedule["slots"] if slot["event_id"] == event_id),
                           key=lambda slot: (slot["start"], slot["id"]))
            output = rundown_document(file_format, event, slots, prokers)
            filename = f"rundown-{event['day']}-{event_id}.{file_format}"
        return send_file(output, mimetype=mimetypes[file_format], as_attachment=True, download_name=filename)

    @app.get("/api/notifications")
    def notifications():
        timestamp = now()
        changes = g.db.execute(
            """SELECT a.id,a.entity,a.action,a.label,a.time,u.name AS actor,e.id AS event_id
               FROM audit a JOIN users u ON u.id=a.actor_id
               LEFT JOIN slots s ON a.entity='slots' AND a.entity_id=s.id
               LEFT JOIN items i ON a.entity='items' AND a.entity_id=i.id
               LEFT JOIN events e ON e.id=CASE a.entity
                   WHEN 'events' THEN a.entity_id WHEN 'slots' THEN s.event_id WHEN 'items' THEN i.event_id END
               WHERE a.entity IN ('events','prokers','slots','items') AND a.actor_id!=? AND a.time>=?
               ORDER BY a.id DESC LIMIT 30""", (g.user["id"], timestamp - 7 * 86400)
        )
        results = []
        for change in changes:
            if change["entity"] == "items":
                route = f"checklist/{change['event_id']}" if change["event_id"] else "checklist"
            elif change["event_id"]:
                route = f"rundown/{change['event_id']}"
            else:
                route = "proker" if change["entity"] == "prokers" else "timeline"
            results.append(dict(id=f"perubahan-{change['id']}", kind="Perubahan", label=change["label"],
                                detail=f"{change['action']} oleh {change['actor']}", time=change["time"], route=route))
        jakarta = ZoneInfo("Asia/Jakarta")
        today = datetime.fromtimestamp(timestamp, jakarta).date()
        tomorrow = (today + timedelta(days=1)).isoformat()
        upcoming = g.db.execute(
            """SELECT e.id,e.day,e.start,e.name,p.name AS proker,
                      COALESCE(NULLIF(TRIM(e.place),''),p.place,'') AS place
               FROM events e LEFT JOIN prokers p ON p.id=e.proker_id
               WHERE e.day BETWEEN ? AND ? ORDER BY e.day,e.start,e.id""",
            (today.isoformat(), tomorrow),
        )
        reminders = []
        for event in upcoming:
            starts = int((datetime.fromisoformat(event["day"]).replace(tzinfo=jakarta) +
                          timedelta(minutes=event["start"])).timestamp())
            if 0 < starts - timestamp <= 86400:
                is_tomorrow = event["day"] == tomorrow
                h1 = is_tomorrow and event["proker"] is not None
                when = "Besok" if is_tomorrow else "Hari ini"
                detail = " · ".join(filter(None, (event["proker"], when, event["place"])))
                reminders.append(dict(id=f"pengingat-{event['id']}-{starts}", kind="Pengingat",
                                      label=event["name"], h1=h1, detail=detail, time=starts,
                                      route=f"rundown/{event['id']}"))
        return jsonify(notifications=reminders + results)

    @app.get("/api/history")
    def history():
        data = g.db.execute(
            """SELECT a.id,a.entity,a.entity_id,a.label,a.action,a.time,COALESCE(u.name,'Impor jadwal') AS editor
               FROM audit a LEFT JOIN users u ON a.actor_id=u.id
               WHERE a.entity!='users' OR ?='admin' ORDER BY a.id DESC LIMIT 150""", (g.user["role"],)
        )
        return jsonify(history=[dict(item) for item in data])

    def move_slots(old, values):
        delta = values["start"] - old["start"]
        bounds = g.db.execute(
            "SELECT min(start),max(end) FROM slots WHERE event_id=?", (old["id"],)
        ).fetchone()
        if bounds[0] is None:
            return
        if bounds[0] + delta < values["start"] or bounds[1] + delta > values["end"]:
            raise Validation("Rundown tidak muat di jam kegiatan yang baru.",
                             {"end": "Pilih rentang jam yang mencakup semua sesi rundown."})
        if delta:
            g.db.execute("UPDATE slots SET start=start+?,end=end+? WHERE event_id=?", (delta, delta, old["id"]))

    def ensure_event_link(table, old, values):
        if table not in {"items", "slots"} or old is None:
            return
        if old["event_id"] != values["event_id"]:
            raise Validation("Ubah item atau sesi dari kegiatan asalnya.")

    @app.route("/api/records/<table>", methods=["POST"])
    @app.route("/api/records/<table>/<int:identifier>", methods=["PATCH", "DELETE"])
    def records(table, identifier=None):
        role("admin", "acara", "pj")
        is_pj = g.user["role"] == "pj"
        if is_pj and table != "slots":
            abort(403)
        if table not in COLLECTIONS:
            abort(404)
        with transaction(g.db):
            old = row(table, identifier) if identifier is not None else None
            if is_pj:
                event_id = old["event_id"] if old else g.data.get("event_id")
                event_id = reference(g.db, {"event_id": event_id}, "event_id", "events", {}, True)
                if event_id is None or not g.db.execute(
                    """SELECT 1 FROM events e JOIN prokers p ON e.proker_id=p.id
                       WHERE e.id=? AND p.assignee_id=?""", (event_id, g.user["id"]),
                ).fetchone():
                    abort(403)
            if request.method == "DELETE":
                if table == "notes":
                    abort(405)
                if table == "prokers":
                    if g.db.execute("SELECT 1 FROM events WHERE proker_id=?", (identifier,)).fetchone():
                        raise Validation("Lepaskan proker dari kegiatan terkait sebelum menghapusnya.", status=409)
                if table == "slots":
                    g.db.execute("UPDATE events SET running_id=NULL, next_at=NULL WHERE running_id=?", (identifier,))
                if table == "events":
                    for child in ("slots", "items", "notes"):
                        for record in g.db.execute(f"SELECT * FROM {child} WHERE event_id=?", (identifier,)):
                            label = record["name"] if child != "notes" else f"Catatan {old['name']}"
                            audit(g.db, child, record["id"], "Hapus bersama kegiatan", label, g.user["id"])
                g.db.execute(f"DELETE FROM {table} WHERE id=?", (identifier,))
                audit(g.db, table, identifier, "Hapus", old["name"], g.user["id"])
                return jsonify(ok=True)
            if table == "notes" and old:
                abort(405)
            values = validate(g.db, table, g.data)
            ensure_event_link(table, old, values)
            warnings = []
            if table == "slots":
                event = row("events", values["event_id"])
                if values["start"] < event["start"] or values["end"] > event["end"]:
                    raise Validation("Jam sesi harus berada dalam jam kegiatan.",
                                     {"start": "Gunakan rentang waktu kegiatan.", "end": "Gunakan rentang waktu kegiatan."})
                conflicts = g.db.execute(
                    """SELECT name FROM slots WHERE event_id=? AND id!=? AND start<? AND end>? ORDER BY start""",
                    (values["event_id"], identifier or 0, values["end"], values["start"]),
                ).fetchall()
                if conflicts:
                    warnings.append("Sesi tumpang tindih dengan " + ", ".join(item["name"] for item in conflicts) + ".")
            if table == "notes":
                values.update(author_id=g.user["id"], created=now())
            if table == "prokers" and g.db.execute(
                "SELECT 1 FROM prokers WHERE name=? AND id!=?", (values["name"], identifier or 0)
            ).fetchone():
                raise Validation("Nama proker sudah dipakai.", {"name": "Pilih nama proker lain."})
            if old is None:
                identifier = insert(g.db, table, values)
                if table == "prokers" and (g.data.get("day") or g.data.get("start") or g.data.get("end")):
                    schedule_data = dict(g.data, proker_id=identifier, ready=False)
                    event_values = validate(g.db, "events", schedule_data)
                    activity = insert(g.db, "events", event_values)
                    audit(g.db, "events", activity, "Tambah", event_values["name"], g.user["id"])
            else:
                if table == "events":
                    move_slots(old, values)
                    if old["day"] != values["day"] or old["start"] != values["start"]:
                        for slot in g.db.execute("SELECT id,name FROM slots WHERE event_id=?", (identifier,)):
                            audit(g.db, "slots", slot["id"], "Geser bersama kegiatan", slot["name"], g.user["id"])
                update(g.db, table, identifier, values)
            label = values.get("name") or f"Catatan {row('events', values['event_id'])['name']}"
            audit(g.db, table, identifier, "Ubah" if old else "Tambah", label, g.user["id"])
            return jsonify(id=identifier, warnings=warnings), 200 if old else 201

    @app.post("/api/items/<int:identifier>/toggle")
    def toggle_item(identifier):
        role("admin", "acara")
        with transaction(g.db):
            item = row("items", identifier)
            fields = {}
            ready = flag(g.data, "ready", fields)
            if fields or "ready" not in g.data:
                raise Validation("Pilih status checklist yang valid.", fields)
            if ready != item["ready"]:
                update(g.db, "items", identifier, {"ready": ready})
                audit(g.db, "items", identifier, "Tandai siap" if ready else "Tandai belum siap",
                      item["name"], g.user["id"])
            return jsonify(ready=ready)

    @app.get("/api/accounts")
    def accounts():
        role("admin")
        columns = ",".join(f'x."{key}"' for key in USER_FIELDS.split(","))
        return jsonify(accounts=[dict(item) for item in g.db.execute(
            f"""SELECT {columns},a.time AS modified,COALESCE(u.name,'Akun awal') AS editor
                FROM users x LEFT JOIN audit a ON a.id=(SELECT id FROM audit
                WHERE entity='users' AND entity_id=x.id ORDER BY id DESC LIMIT 1)
                LEFT JOIN users u ON a.actor_id=u.id WHERE x.role!='anggota' ORDER BY x.name"""
        )], uses_configured_password=initial_password is not None)

    @app.post("/api/accounts")
    def new_account():
        role("admin")
        fields = {}
        name = require_text(g.data, "name", fields, "Nama", True, 120)
        username = require_text(g.data, "username", fields, "Username", True, 32).lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,31}", username):
            fields["username"] = "Gunakan 3–32 huruf, angka, titik, garis bawah, atau tanda hubung."
        account_role = g.data.get("role")
        if not isinstance(account_role, str) or account_role not in ROLES:
            fields["role"] = "Pilih salah satu peran."
        if fields:
            raise Validation("Periksa kembali isian akun.", fields)
        encoded = password_hash(initial_password or password_field(g.data))
        with transaction(g.db):
            if g.db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                raise Validation("Username sudah dipakai.", {"username": "Pilih username lain."})
            identifier = insert(g.db, "users", {
                "name": name, "username": username, "role": account_role, "password": encoded,
            })
            audit(g.db, "users", identifier, "Tambah akun", name, g.user["id"])
            return jsonify(id=identifier), 201

    @app.post("/api/accounts/reset-temporary")
    def reset_temporary_passwords():
        role("admin")
        if initial_password is None:
            raise Validation("Atur password sementara di konfigurasi server terlebih dahulu.")
        return jsonify(count=reset_temporary_accounts(g.db, initial_password, g.user["id"]))

    @app.patch("/api/accounts/<int:identifier>")
    def edit_account(identifier):
        role("admin")
        with transaction(g.db):
            account = row("users", identifier)
            if account["role"] not in ROLES:
                abort(404)
            action = g.data.get("action")
            if action == "role":
                value = g.data.get("role")
                if not isinstance(value, str) or value not in ROLES:
                    raise Validation("Pilih peran akun.", {"role": "Peran tidak valid."})
                changes = {"role": value}
            elif action == "reset":
                changes = {"temporary": 1, "password": password_hash(initial_password or password_field(g.data))}
            elif action == "active":
                if not isinstance(g.data.get("active"), bool):
                    raise Validation("Pilih status akun.")
                changes = {"active": int(g.data["active"])}
            else:
                raise Validation("Aksi akun tidak dikenali.")
            if identifier == g.user["id"]:
                raise Validation("Kelola password sendiri dari menu Akun. Peran dan status sendiri tidak dapat diubah.")
            if account["role"] == "admin" and account["active"] and (
                changes.get("role", "admin") != "admin" or not changes.get("active", True)
            ):
                if g.db.execute("SELECT count(*) FROM users WHERE role='admin' AND active=1").fetchone()[0] < 2:
                    raise Validation("Minimal satu admin harus tetap aktif.")
            update(g.db, "users", identifier, changes)
            g.db.execute("DELETE FROM sessions WHERE user_id=?", (identifier,))
            audit(g.db, "users", identifier, {
                "role": "Ubah peran", "reset": "Reset password",
                "active": "Aktifkan akun" if changes.get("active") else "Nonaktifkan akun",
            }[action], account["name"], g.user["id"])
            return jsonify(ok=True)

    return app
