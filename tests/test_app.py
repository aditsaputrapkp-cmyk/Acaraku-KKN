import csv
import secrets
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from app import COOKIE, backup_database, create_app, seed_database
from turso_db import connect_libsql

HEADERS = {"X-Acaraku-Request": "1"}


class ApplicationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.db = str(Path(cls.temp.name) / "test.sqlite3")
        cls.credentials = dict((username, password) for username, password, _ in seed_database(cls.db, demo=True))
        cls.app = create_app({"DATABASE": cls.db, "TESTING": True})

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def request(self, client, method, path, **data):
        return client.open("/api/" + path, method=method, json=data, headers=HEADERS)

    def login(self, username):
        current = self.credentials[username]
        client = self.app.test_client()
        response = self.request(client, "POST", "login", username=username, password=current)
        self.assertEqual(response.status_code, 200)
        self.assertIn("HttpOnly", response.headers["Set-Cookie"])
        self.assertTrue(response.json["user"]["temporary"])
        self.assertEqual(client.get("/api/overview").status_code, 403)
        updated = current + "X"
        self.assertEqual(self.request(client, "POST", "password", current=current,
                                      password=updated, confirmation=updated).status_code, 200)
        self.credentials[username] = updated
        self.assertEqual(client.get("/api/overview").status_code, 200)
        return client

    def test_deployment_initialization_and_backup(self):
        folder = Path(self.temp.name)
        source = folder / "deployment.sqlite3"
        destination = folder / "backup" / "deployment.sqlite3"
        client = create_app({"DATABASE": str(source), "TESTING": True}).test_client()
        self.assertEqual(client.get("/healthz").json, {"status": "ok"})
        self.assertEqual(len(client.get("/api/public/overview").json["events"]), 33)
        day_zero = client.get("/api/public/export/csv/timeline?week=0")
        self.assertEqual(day_zero.status_code, 200)
        self.assertIn(b"2027-01-10,Pagi,09:00,12:00", day_zero.data)
        self.assertNotIn(b"2027-01-11", day_zero.data)
        week_one = client.get("/api/public/export/csv/timeline?week=1")
        rows = list(csv.DictReader(StringIO(week_one.data.decode("utf-8-sig"))))
        january_13 = [row for row in rows if row["Tanggal"] == "2027-01-13"]
        self.assertEqual([(row["Mulai WIB"], row["Selesai WIB"]) for row in january_13],
                         [("09:00", "12:00"), ("14:00", "17:00")])
        self.assertIn("Sosialisasi Hair Oil / VCO / Sosialisasi DAGUSIBU", january_13[1]["Kegiatan"])
        final_day = client.get("/api/public/export/csv/timeline?week=3")
        self.assertEqual(final_day.status_code, 200)
        self.assertIn(b"2027-01-25,Malam,19:00,21:30", final_day.data)
        self.assertNotIn(b"2027-01-24", final_day.data)
        self.assertEqual(client.get("/api/accounts").status_code, 401)

        username, password, role = seed_database(source, admin_name="Admin Uji", username="deploy.admin")[0]
        self.assertEqual(role, "admin")
        self.assertEqual(seed_database(source, admin_name="Admin Lain", username="other.admin"), [])
        self.assertEqual(self.request(client, "POST", "login", username=username, password="salah").status_code, 401)
        self.assertEqual(self.request(client, "POST", "login", username=username, password=password).status_code, 200)

        backup_database(source, destination)
        with self.assertRaises(FileExistsError):
            backup_database(source, destination)
        with closing(sqlite3.connect(destination)) as snapshot:
            self.assertEqual(snapshot.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(snapshot.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(snapshot.execute("SELECT count(*) FROM events").fetchone()[0], 33)
            self.assertEqual(snapshot.execute("SELECT count(*) FROM users").fetchone()[0], 1)
            self.assertEqual(snapshot.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)
            self.assertEqual(snapshot.execute("SELECT count(*) FROM attempts").fetchone()[0], 0)
        restored = create_app({"DATABASE": str(destination), "TESTING": True}).test_client()
        self.assertEqual(self.request(restored, "POST", "login", username=username, password=password).status_code, 200)

    def test_configured_temporary_password(self):
        database = Path(self.temp.name) / "configured-password.sqlite3"
        previous = "Previous-demo-71"
        configured = "Configured-demo-83"
        personal = "Personal-demo-94"
        with patch.dict("os.environ", {"ACARAKU_TEMP_PASSWORD": previous}):
            self.assertEqual({password for _, password, _ in seed_database(database, demo=True)}, {previous})
        with patch.dict("os.environ", {"ACARAKU_TEMP_PASSWORD": configured}):
            app = create_app({"DATABASE": str(database), "TESTING": True})
        admin = app.test_client()
        member = app.test_client()
        self.assertEqual(self.request(admin, "POST", "login", username="admin.demo", password=previous).status_code, 200)
        self.assertEqual(self.request(admin, "POST", "password", current=previous, password=personal,
                                      confirmation=personal).status_code, 200)
        self.assertEqual(self.request(member, "POST", "login", username="acara.demo", password=previous).status_code, 200)
        self.assertEqual(self.request(member, "POST", "accounts/reset-temporary").status_code, 403)
        self.assertEqual(self.request(admin, "POST", "accounts/reset-temporary").json, {"count": 1})
        self.assertEqual(self.request(admin, "POST", "accounts/reset-temporary").json, {"count": 0})
        self.assertEqual(member.get("/api/me").status_code, 401)
        self.assertEqual(self.request(member, "POST", "login", username="acara.demo", password=previous).status_code, 401)
        response = self.request(member, "POST", "login", username="acara.demo", password=configured)
        self.assertTrue(response.json["user"]["temporary"])
        self.assertEqual(member.get("/api/overview").status_code, 403)
        self.assertEqual(self.request(member, "POST", "password", current=configured, password=personal,
                                      confirmation=personal).status_code, 200)
        created = self.request(admin, "POST", "accounts", name="PJ Tes", username="pj.tes", role="pj")
        self.assertEqual(created.status_code, 201)
        self.assertTrue(self.request(app.test_client(), "POST", "login", username="pj.tes",
                                     password=configured).json["user"]["temporary"])
        self.assertEqual(self.request(admin, "POST", "accounts/reset-temporary").json, {"count": 0})
        self.assertEqual(self.request(app.test_client(), "POST", "login", username="admin.demo",
                                      password=personal).status_code, 200)

    def test_logout_with_libsql_connector(self):
        database = Path(self.temp.name) / "libsql-logout.sqlite3"
        username, password, _ = seed_database(database, admin_name="Admin LibSQL", username="admin.libsql")[0]
        app = create_app({"TESTING": True, "COOKIE_SECURE": True},
                         database_connector=lambda: connect_libsql(str(database), ""))
        client = app.test_client()
        self.assertEqual(self.request(client, "POST", "login", username=username, password=password).status_code, 200)
        session = client.get_cookie(COOKIE)
        response = self.request(client, "POST", "logout")
        self.assertEqual(response.json, {"ok": True})
        self.assertIsNone(client.get_cookie(COOKIE))
        self.assertIsNotNone(session)
        client.set_cookie(session.key, session.value)
        self.assertEqual(client.get("/api/me").status_code, 401)

    def test_full_workflow_and_audit(self):
        guest = self.app.test_client()
        self.assertEqual(guest.get("/api/overview").status_code, 401)
        self.assertEqual(guest.get("/api/accounts").status_code, 401)
        self.assertEqual(guest.get("/api/history").status_code, 401)
        self.assertEqual(guest.get("/api/notifications").status_code, 401)
        self.assertEqual(self.request(guest, "POST", "records/events", name="Tidak diizinkan").status_code, 401)
        self.assertEqual(guest.post("/api/login", json={}).status_code, 403)
        admin = self.login("admin.demo")
        source = admin.get("/api/overview").json
        self.assertEqual(len(source["prokers"]), 5)
        self.assertEqual(len(source["events"]), 33)
        self.assertEqual(len(source["slots"]), 34)
        self.assertEqual(len({event["day"] for event in source["events"]}), 16)
        dagusibu = next(event for event in source["events"] if event["name"] == "Sosialisasi DAGUSIBU")
        self.assertEqual((dagusibu["day"], dagusibu["start"], dagusibu["end"]), ("2027-01-13", 975, 1020))
        hair = next(event for event in source["events"] if event["name"] == "Sosialisasi Hair Oil / VCO")
        self.assertEqual((hair["day"], hair["start"], hair["end"]), ("2027-01-13", 840, 960))
        self.assertEqual(sum(slot["event_id"] == hair["id"] for slot in source["slots"]), 3)
        filtered = guest.get("/api/public/export/csv/timeline?week=2")
        self.assertIn("timeline-kkn.csv", filtered.headers["Content-Disposition"])
        self.assertTrue(filtered.data.startswith(b"\xef\xbb\xbf"))
        timeline = list(csv.DictReader(StringIO(filtered.data.decode("utf-8-sig"))))
        self.assertEqual(len(timeline), 14)
        self.assertTrue(all(row["Tanggal"] >= "2027-01-18" for row in timeline))
        pdf = guest.get(f"/api/public/export/pdf/rundown/{dagusibu['id']}")
        self.assertEqual(pdf.content_type, "application/pdf")
        self.assertTrue(pdf.data.startswith(b"%PDF-"))
        self.assertEqual(guest.get("/api/public/export/pdf/rundown/9999").status_code, 404)
        for username, user_role in (("tim.acara", "acara"), ("tim.pj", "pj")):
            self.credentials[username] = secrets.token_urlsafe(12)
            result = self.request(admin, "POST", "accounts", name=username, username=username,
                                  password=self.credentials[username], role=user_role)
            self.assertEqual(result.status_code, 201)
            if user_role == "pj":
                pj_id = result.json["id"]
        acara = self.login("tim.acara")
        pj = self.login("tim.pj")
        self.assertEqual(acara.get("/api/accounts").status_code, 403)
        self.assertEqual(pj.get("/api/accounts").status_code, 403)

        event_fields = dict(day="2027-01-15", shift="Sore", start="14:00", end="17:00",
                            proker_id=source["prokers"][0]["id"], name="Demo Rocket Stove")
        invalid = self.request(acara, "POST", "records/events", **dict(event_fields, end="13:00"))
        self.assertEqual(invalid.status_code, 422)
        self.assertIn("end", invalid.json["fields"])
        event = self.request(acara, "POST", "records/events", **event_fields)
        self.assertEqual(event.status_code, 201)
        event_id = event.json["id"]

        first = self.request(acara, "POST", "records/slots", event_id=event_id,
                             name="Pembukaan", start="14:00", end="14:30")
        self.assertEqual(first.status_code, 201)
        second = self.request(acara, "POST", "records/slots", event_id=event_id,
                              name="Praktik", start="14:15", end="14:45")
        self.assertEqual(second.status_code, 201)
        self.assertIn("tumpang tindih", second.json["warnings"][0])
        self.assertEqual(self.request(acara, "POST", "records/slots",
                         event_id=event_id,name="Di luar jam",start="13:00",end="14:00").status_code, 422)
        self.assertEqual(self.request(acara, "PATCH", f"records/events/{event_id}",
                                      **dict(event_fields, day="2027-01-16", start="15:00", end="18:00")).status_code, 200)
        view = guest.get("/api/public/overview").json
        shifted = next(slot for slot in view["slots"] if slot["id"] == first.json["id"])
        self.assertEqual(shifted["start"], 900)
        self.assertEqual(next(event for event in view["events"] if event["id"] == event_id)["day"], "2027-01-16")
        self.assertNotIn("editor", shifted)
        self.assertNotIn("assignee_id", shifted)
        self.assertEqual(view["people"], [])
        item = self.request(acara, "POST", "records/items", event_id=event_id, name="Sarung tangan", quantity="2 pasang")
        self.assertEqual(item.status_code, 201)
        item_id = item.json["id"]
        self.assertEqual(self.request(guest, "POST", f"items/{item_id}/toggle", ready=True).status_code, 401)
        self.assertEqual(self.request(acara, "POST", f"items/{item_id}/toggle", ready=True).json["ready"], 1)
        self.assertEqual(self.request(acara, "POST", "records/notes", event_id=event_id, obstacle="Hujan").status_code, 201)
        self.assertEqual(guest.get("/api/public/overview").json["notes"], [])
        changes = admin.get("/api/notifications").json["notifications"]
        self.assertTrue(any(item["label"] == "Demo Rocket Stove" and item["route"] == f"rundown/{event_id}" for item in changes))
        self.assertFalse(any(item["label"].startswith("Catatan ") for item in changes))
        self.assertFalse(any(item["label"] == "Demo Rocket Stove" for item in acara.get("/api/notifications").json["notifications"]))
        exported = guest.get(f"/api/public/export/csv/rundown/{event_id}")
        self.assertIn(b"Praktik", exported.data)
        self.assertNotIn(b"Hujan", exported.data)

        proker = source["prokers"][0]
        proker_fields = {key: proker[key] for key in ("name", "color", "pj", "place")}
        self.assertEqual(self.request(admin, "PATCH", f"records/prokers/{proker['id']}",
                                      **proker_fields, assignee_id=pj_id).status_code, 200)
        slot_fields = dict(name="Sesi PJ", event_id=event_id, start="16:00", end="16:15")
        self.assertEqual(self.request(pj, "POST", "records/slots", **dict(slot_fields, event_id=dagusibu["id"])).status_code, 403)
        self.assertEqual(self.request(pj, "PATCH", f"records/events/{event_id}", **event_fields).status_code, 403)
        self.assertEqual(self.request(pj, "POST", f"items/{item_id}/toggle", ready=False).status_code, 403)
        pj_slot = self.request(pj, "POST", "records/slots", **slot_fields)
        self.assertEqual(pj_slot.status_code, 201)
        pj_endpoint = f"records/slots/{pj_slot.json['id']}"
        self.assertEqual(self.request(pj, "PATCH", pj_endpoint, **dict(slot_fields, name="Sesi PJ diperbarui")).status_code, 200)
        self.assertEqual(self.request(pj, "DELETE", pj_endpoint).status_code, 200)
        self.assertEqual(self.request(acara, "POST", f"events/{event_id}/run", action="start").status_code, 404)

        account = next(user for user in admin.get("/api/accounts").json["accounts"] if user["username"] == "tim.acara")
        endpoint = f"accounts/{account['id']}"
        self.assertEqual(self.request(admin, "PATCH", endpoint, action="active", active=False).status_code, 200)
        self.assertEqual(acara.get("/api/overview").status_code, 401)
        self.assertEqual(self.request(acara, "POST", "login", username="tim.acara", password=self.credentials["tim.acara"]).status_code, 401)
        self.assertTrue(any(item["editor"]=="tim.acara" for item in admin.get("/api/history").json["history"]))
        self.assertEqual(self.request(admin, "PATCH", endpoint, action="active", active=True).status_code, 200)
        self.assertEqual(self.request(admin, "PATCH", endpoint, action="role", role="anggota").status_code, 422)
        self.assertEqual(self.request(admin, "POST", "accounts", name="Anggota", username="tim.anggota",
                                      role="anggota", password=secrets.token_urlsafe(12)).status_code, 422)
        reset_password = secrets.token_urlsafe(12)
        self.assertEqual(self.request(admin, "PATCH", endpoint, action="reset", password=reset_password).status_code, 200)
        reset_login = self.request(acara, "POST", "login", username="tim.acara", password=reset_password)
        self.assertEqual(reset_login.status_code, 200)
        self.assertEqual(reset_login.json["user"]["role"], "acara")
        self.assertTrue(reset_login.json["user"]["temporary"])

        scheduled = self.request(admin, "POST", "records/prokers", name="Proker Uji", day="2027-01-24",
                                 start="10:00", end="11:00", shift="Pagi")
        self.assertEqual(scheduled.status_code, 201)
        activity = next(row for row in admin.get("/api/overview").json["events"] if row["proker_id"] == scheduled.json["id"])
        self.assertEqual(self.request(admin, "DELETE", f"records/prokers/{scheduled.json['id']}").status_code, 409)
        self.assertEqual(self.request(admin, "DELETE", f"records/events/{activity['id']}").status_code, 200)
        self.assertEqual(self.request(admin, "DELETE", f"records/prokers/{scheduled.json['id']}").status_code, 200)

        self.assertEqual(self.request(admin, "DELETE", f"records/events/{event_id}").status_code, 200)
        self.assertEqual(self.request(admin, "POST", "logout").status_code, 200)
        self.assertEqual(admin.get("/api/overview").status_code, 401)

        reference_time = datetime(2027, 1, 13, 13, 5, tzinfo=ZoneInfo("Asia/Jakarta"))
        with patch("app.now", return_value=int(reference_time.timestamp())):
            future = self.app.test_client()
            response = self.request(future, "POST", "login", username="admin.demo", password=self.credentials["admin.demo"])
            self.assertEqual(response.status_code, 200)
            reminders = [item for item in future.get("/api/notifications").json["notifications"] if item["kind"] == "Pengingat"]
            self.assertIn(f"rundown/{dagusibu['id']}", [item["route"] for item in reminders])
            self.assertTrue(all(0 < item["time"] - reference_time.timestamp() <= 86400 for item in reminders))
            today = next(item for item in reminders if item["route"] == f"rundown/{dagusibu['id']}")
            self.assertFalse(today["h1"])
            self.assertIn("Hari ini", today["detail"])

        def reminders_at(timestamp):
            with patch("app.now", return_value=timestamp):
                return {item["route"]: item for item in future.get("/api/notifications").json["notifications"]
                        if item["kind"] == "Pengingat"}

        start = int(datetime(2027, 1, 13, 16, 15, tzinfo=ZoneInfo("Asia/Jakarta")).timestamp())
        route = f"rundown/{dagusibu['id']}"
        self.assertNotIn(route, reminders_at(start - 86401))
        tomorrow = reminders_at(start - 86400)[route]
        self.assertTrue(tomorrow["h1"])
        self.assertIn("DAGUSIBU · Besok", tomorrow["detail"])
        self.assertEqual(tomorrow["id"], today["id"])
        self.assertEqual(tomorrow["time"], start)
        self.assertNotIn(route, reminders_at(start))
        general = reminders_at(int(datetime(2027, 1, 9, 15, tzinfo=ZoneInfo("Asia/Jakarta")).timestamp()))
        self.assertTrue(general)
        self.assertFalse(any(item["h1"] for item in general.values()))


if __name__ == "__main__":
    unittest.main()
