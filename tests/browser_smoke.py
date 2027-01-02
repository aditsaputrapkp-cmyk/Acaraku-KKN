"""Run with Playwright installed: python tests/browser_smoke.py."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)


def login(page, url, username, secret, replacement):
    page.set_default_timeout(15000)
    page.emulate_media(reduced_motion="reduce")
    page.goto(url)
    page.get_by_label("Username", exact=True).fill(username)
    page.get_by_label("Password", exact=True).fill(secret)
    page.get_by_role("button", name="Masuk", exact=True).click()
    expect(page.get_by_role("heading", name="Ganti password pertama")).to_be_visible()
    page.get_by_label("Password sementara", exact=False).fill(secret)
    page.get_by_label("Password baru", exact=True).fill(replacement)
    page.get_by_label("Ulangi password baru", exact=True).fill(replacement)
    page.get_by_role("button", name="Simpan password").click()
    expect(page.get_by_role("heading", name="Papan Rundown Posko")).to_be_visible()


def choose_mobile_option(page, label, choice):
    editor = page.locator("#editor[open]")
    trigger = (editor if editor.count() else page).get_by_role("button", name=label, exact=True)
    expect(trigger.locator("xpath=preceding-sibling::select")).to_be_hidden()
    trigger.click()
    picker = page.get_by_role("dialog", name=label, exact=True)
    expect(picker).to_have_css("background-color", "rgb(20, 40, 34)")
    picker.get_by_role("button", name=choice, exact=True).click()
    expect(picker).to_have_count(0)
    expect(trigger).to_have_text(choice)


def check_proker_reminder(context, url, rundown_url):
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(15000)
    page.set_viewport_size({"width": 360, "height": 800})
    page.emulate_media(reduced_motion="reduce")
    # Count the tones actually scheduled via Web Audio, including after a reload.
    page.add_init_script("""
        window.tones = [];
        const start = OscillatorNode.prototype.start;
        OscillatorNode.prototype.start = function (...args) {
            window.tones.push(this.frequency.value);
            return start.apply(this, args);
        };
    """)
    reminder = dict(id="pengingat-ui-1", kind="Pengingat", h1=True, label="Persiapan kompor",
                    detail="Rocket Stove · Besok · Balai Desa", time=int(time.time())+86400,
                    route=rundown_url.split("#")[1])
    page.route("**/api/notifications", lambda route: route.fulfill(json={"notifications": [reminder]}))
    page.goto(url+"/#dashboard")
    banner = page.locator(".proker-reminder")
    expect(banner).to_contain_text("H-1 · Persiapan kompor")
    expect(banner).to_contain_text("Rocket Stove · Besok · Balai Desa")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if os.environ.get("ACARAKU_TEST_SCREENSHOTS"):
        directory = Path(os.environ["ACARAKU_TEST_SCREENSHOTS"])
        directory.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=directory/"proker-h1.png")
    bell = page.get_by_role("link", name="Notifikasi")
    bell.click()
    expect(page.get_by_text("H-1 Proker", exact=True)).to_be_visible()
    page.wait_for_function("window.tones.length === 2")
    if os.environ.get("ACARAKU_TEST_SCREENSHOTS"):
        page.screenshot(path=directory/"notifikasi-h1.png")
    assert page.evaluate("window.tones") == [680, 940]
    page.reload()
    expect(page.get_by_text("H-1 Proker", exact=True)).to_be_visible()
    page.get_by_role("link", name="Dashboard", exact=True).click()
    expect(banner).to_be_visible()
    assert page.evaluate("window.tones") == []
    banner.get_by_role("link").click()
    expect(page).to_have_url(rundown_url)
    bell.click()
    expect(page.get_by_role("button", name="Tandai semua dibaca")).to_have_count(0)
    page.get_by_role("button", name="Coba suara").click()
    page.wait_for_function("window.tones.length === 2")
    page.get_by_role("button", name="Suara notifikasi").click()
    reminder["id"] = "pengingat-ui-2"
    page.goto(url+"/#dashboard")
    page.reload()
    expect(banner).to_be_visible()
    bell.click()
    expect(page.get_by_role("button", name="Suara notifikasi")).to_have_attribute("aria-pressed", "false")
    assert page.evaluate("window.tones") == []
    assert not errors, errors
    page.close()


def browser_test(url, credentials):
    expect.set_options(timeout=15000)
    with sync_playwright() as p:
        executable = os.environ.get("ACARAKU_CHROMIUM")
        browser = p.chromium.launch(executable_path=executable)
        admin_context = browser.new_context(viewport={"width": 1440, "height": 1000})
        page = admin_context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        login(page, url, "admin.demo", credentials["admin.demo"], credentials["admin.demo"] + "x")
        page.get_by_role("link", name="Kelola Akun", exact=True).first.click()
        expect(page.get_by_role("heading", name="Kelola Akun")).to_be_visible()
        page.get_by_role("link", name="Kembali ke Dashboard", exact=True).click()
        expect(page.get_by_role("heading", name="Papan Rundown Posko")).to_be_visible()
        page.get_by_role("link", name="Akun", exact=True).click()
        page.get_by_role("link", name="Kelola Akun", exact=True).last.click()
        expect(page.get_by_role("link", name="Kembali ke Akun", exact=True)).to_be_visible()
        for role, username in (("Anak Acara", "ui.acara"), ("PJ Proker", "ui.pj")):
            credentials[username] = credentials["admin.demo"] + username
            page.get_by_role("button", name="Tambah akun", exact=True).click()
            modal = page.get_by_role("dialog")
            role_input = modal.get_by_role("combobox", name="Peran", exact=True)
            expect(role_input.locator("option")).to_have_text(["Admin", "Anak Acara", "PJ Proker"])
            modal.get_by_label("Nama", exact=True).fill("Tes " + role)
            modal.get_by_label("Username", exact=False).fill(username)
            modal.get_by_label("Password sementara", exact=False).fill(credentials[username])
            role_input.select_option(label=role)
            modal.get_by_role("button", name="Simpan", exact=True).click()
            expect(modal).to_have_count(0)
        expect(page.get_by_text("@ui.pj · PJ Proker")).to_be_visible()
        role_row = page.locator(".account-row").filter(has_text="@ui.pj")
        page.set_viewport_size({"width": 390, "height": 844})
        for role in ("Anak Acara", "PJ Proker"):
            role_row.get_by_role("button", name="Ubah peran").click()
            choose_mobile_option(page, "Peran", role)
            modal.get_by_role("button", name="Simpan", exact=True).click()
            expect(role_row).to_contain_text(f"@ui.pj · {role}")
        role_row.get_by_role("button", name="Ubah peran").click()
        modal.get_by_role("button", name="Kembali", exact=True).click()
        expect(modal).to_have_count(0)
        page.set_viewport_size({"width": 1440, "height": 1000})

        editor = browser.new_page(viewport={"width": 390, "height": 844})
        editor.on("pageerror", lambda error: errors.append(str(error)))
        login(editor, url, "ui.acara", credentials["ui.acara"], credentials["ui.acara"] + "x")
        editor.get_by_role("link", name="Timeline", exact=True).click()
        editor.get_by_role("button", name="Tambah Kegiatan", exact=True).click()
        modal = editor.get_by_role("dialog")
        modal.get_by_label("Nama kegiatan", exact=False).fill("Roket · uji antarmuka")
        modal.get_by_label("Tanggal pelaksanaan", exact=False).fill("2027-01-17")
        modal.get_by_label("Jam mulai", exact=False).fill("15:00")
        modal.get_by_label("Jam selesai", exact=False).fill("17:00")
        choose_mobile_option(editor, "Fokus proker", "Rocket Stove")
        expect(modal.get_by_label("Nama kegiatan", exact=False)).to_have_value("Roket · uji antarmuka")
        modal.get_by_role("button", name="Simpan", exact=True).click()
        editor.get_by_role("link", name="Roket · uji antarmuka", exact=True).click()
        editor.get_by_role("button", name="Buat Rundown", exact=True).click()
        for name, start, end in (("Pembukaan UI", "15:00", "15:25"), ("Praktik UI", "15:20", "15:50")):
            modal.get_by_label("Nama sesi", exact=False).fill(name)
            modal.get_by_label("Jam mulai", exact=False).fill(start)
            modal.get_by_label("Jam selesai", exact=False).fill(end)
            modal.get_by_role("button", name="Simpan", exact=True).click()
            if name=="Pembukaan UI":
                editor.get_by_role("button", name="Tambah sesi", exact=True).click()
            else:
                expect(modal.get_by_role("alert")).to_contain_text("Jam tumpang tindih")
                modal.get_by_role("button", name="Simpan", exact=True).click()
        expect(editor.get_by_text("Ada sesi dengan jam tumpang tindih.")).to_be_visible()
        expect(editor.get_by_role("heading", name="Daftar sesi")).to_be_visible()
        expect(editor.get_by_role("button", name="Mulai sesi", exact=True)).to_have_count(0)
        expect(editor.get_by_role("heading", name="Mode Hari-H", exact=True)).to_have_count(0)
        editor.get_by_role("button", name="Buka semua", exact=True).click()
        expect(editor.locator(".slot details[open]")).to_have_count(2)
        editor.get_by_role("button", name="Tutup semua", exact=True).click()
        expect(editor.locator(".slot details[open]")).to_have_count(0)
        editor.locator(".slot summary").first.click()
        editor.get_by_role("button", name="Tutup semua", exact=True).click()
        expect(editor.locator(".slot details[open]")).to_have_count(0)
        rundown_url=editor.url

        editor.get_by_role("link", name="Buka Checklist", exact=True).click()
        editor.get_by_role("link", name="Kembali ke Rundown Detail", exact=True).click()
        expect(editor.get_by_role("heading", name="Rundown Detail", exact=True)).to_be_visible()
        editor.get_by_role("link", name="Buka Checklist", exact=True).click()
        editor.get_by_role("button", name="Tambah barang", exact=True).first.click()
        modal.get_by_label("Nama barang", exact=False).fill("Sarung tangan UI")
        modal.get_by_role("button", name="Simpan", exact=True).click()
        editor.get_by_role("checkbox", name="Tandai Sarung tangan UI siap").check()
        expect(editor.get_by_text("1 dari 1 siap")).to_be_visible()
        checklist_url=editor.url

        editor.goto(url+"/#proker")
        rocket = editor.locator(".proker-panel").filter(has=editor.get_by_role("heading", name="Rocket Stove", exact=True))
        rocket.get_by_role("button", name="Edit proker").click()
        choose_mobile_option(editor, "Akun penanggung jawab", "Tes PJ Proker")
        modal.get_by_role("button", name="Simpan", exact=True).click()
        expect(rocket.get_by_text("Tes PJ Proker", exact=True)).to_be_visible()
        pj = browser.new_page(viewport={"width":390,"height":844})
        pj.on("pageerror", lambda error: errors.append(str(error)))
        login(pj,url,"ui.pj",credentials["ui.pj"],credentials["ui.pj"]+"x")
        pj.goto(rundown_url)
        pj.get_by_role("button", name="Buka semua", exact=True).click()
        expect(pj.get_by_role("button", name="Edit sesi", exact=True)).to_have_count(2)
        expect(pj.get_by_role("button", name="Edit kegiatan", exact=True)).to_have_count(0)
        pj.get_by_role("link", name="Akun", exact=True).click()
        expect(pj.get_by_role("heading", name="Tugas saya")).to_be_visible()
        expect(pj.get_by_role("link", name="Rocket Stove PJ proker")).to_be_visible()
        expect(pj.get_by_role("link", name="Kelola Akun")).to_have_count(0)

        page.get_by_role("link", name="Notifikasi", exact=False).click()
        expect(page.get_by_role("heading", name="Notifikasi", exact=True)).to_be_visible()
        expect(page.get_by_text("Roket · uji antarmuka", exact=True)).to_be_visible()
        sound = page.get_by_role("button", name="Suara notifikasi", exact=True)
        expect(sound).to_have_attribute("aria-pressed", "true")
        sound.click()
        expect(sound).to_have_attribute("aria-pressed", "false")
        page.get_by_role("button", name="Tandai semua dibaca", exact=True).click()
        page.reload()
        expect(page.get_by_text("Roket · uji antarmuka", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Tandai semua dibaca", exact=True)).to_have_count(0)
        expect(sound).to_have_attribute("aria-pressed", "false")
        sound.click()
        expect(sound).to_have_attribute("aria-pressed", "true")
        check_proker_reminder(page.context, url, rundown_url)

        viewer=browser.new_page(viewport={"width":320,"height":780}, has_touch=True, is_mobile=True)
        viewer.emulate_media(reduced_motion="reduce")
        viewer.on("pageerror", lambda error: errors.append(str(error)))
        viewer.goto(url)
        viewer.get_by_role("link", name="Lihat Jadwal", exact=True).click()
        expect(viewer.get_by_role("heading", name="Papan Rundown Posko")).to_be_visible()
        viewer.get_by_role("link", name="Masuk", exact=True).click()
        expect(viewer.get_by_role("heading", name="Masuk ke AcaraKu KKN")).to_be_visible()
        viewer.goto(url+"/#timeline")
        expect(viewer.get_by_role("heading",name="Timeline Besar")).to_be_visible()
        viewer.get_by_role("link",name="Ke konten utama").focus()
        viewer.keyboard.press("Enter")
        expect(viewer.locator("#main")).to_be_focused()
        expect(viewer).to_have_url(url+"/#timeline")
        week = viewer.get_by_role("button",name="Minggu",exact=True)
        week.click()
        expect(viewer.get_by_role("dialog",name="Minggu").locator('[aria-current="true"]')).to_have_text("Semua minggu")
        viewer.keyboard.press("Escape")
        expect(week).to_be_focused()
        choose_mobile_option(viewer, "Minggu", "Hari 0 · 10 Jan")
        expect(viewer.locator(".timeline-day")).to_have_count(1)
        expect(viewer.locator(".timeline-day")).to_contain_text("Hari 0")
        choose_mobile_option(viewer, "Minggu", "Minggu 2 · 18–24 Jan")
        expect(viewer.get_by_role("link",name="Roket · uji antarmuka",exact=True)).to_have_count(0)
        choose_mobile_option(viewer, "Minggu", "Minggu 1 · 11–17 Jan")
        block = viewer.locator(".timeline-block")
        expect(block.get_by_role("link",name="Sosialisasi Hair Oil / VCO")).to_be_visible()
        expect(block.get_by_role("link",name="Sosialisasi DAGUSIBU")).to_be_visible()
        expect(block).not_to_contain_text("16.15")
        expect(viewer.get_by_role("link",name="Roket · uji antarmuka",exact=True)).to_be_visible()
        viewer.get_by_role("button", name="Unduh Timeline", exact=True).click()
        with viewer.expect_download() as timeline_download:
            viewer.get_by_role("link", name="Unduh CSV", exact=True).click()
        assert timeline_download.value.suggested_filename == "timeline-kkn.csv"
        assert "Roket · uji antarmuka" in timeline_download.value.path().read_text(encoding="utf-8-sig")
        viewer.get_by_role("dialog").get_by_role("button", name="Kembali", exact=True).click()
        viewer.get_by_role("link",name="Cari jadwal").click()
        viewer.get_by_label("Kata kunci").fill("uji antarmuka")
        viewer.get_by_role("button",name="Cari",exact=True).click()
        viewer.get_by_role("link",name="Roket · uji antarmuka",exact=False).click()
        expect(viewer.get_by_role("heading",name="Rundown Detail")).to_be_visible()
        viewer.get_by_role("button", name="Unduh Rundown", exact=True).click()
        with viewer.expect_download() as rundown_download:
            viewer.get_by_role("link", name="Unduh PDF", exact=True).click()
        assert rundown_download.value.suggested_filename.endswith(".pdf")
        assert rundown_download.value.path().read_bytes().startswith(b"%PDF-")
        viewer.get_by_role("dialog").get_by_role("button", name="Kembali", exact=True).click()
        viewer.goto(rundown_url)
        expect(viewer.get_by_role("heading",name="Rundown Detail")).to_be_visible()
        expect(viewer.get_by_text("Praktik UI").last).to_be_visible()
        expect(viewer.get_by_role("heading",name="Mode Hari-H")).to_have_count(0)
        expect(viewer.get_by_role("button",name="Edit kegiatan")).to_have_count(0)
        viewer.get_by_role("button", name="Buka semua", exact=True).click()
        expect(viewer.locator(".slot details[open]")).to_have_count(2)
        viewer.get_by_role("button", name="Tutup semua", exact=True).click()
        expect(viewer.locator(".slot details[open]")).to_have_count(0)
        viewer.goto(checklist_url)
        expect(viewer.get_by_text("Sarung tangan UI")).to_be_visible()
        expect(viewer.get_by_role("checkbox")).to_have_count(0)
        response=viewer.request.post(url+"/api/records/items",headers={"X-Acaraku-Request":"1"},data={"name":"uji"})
        assert response.status==401
        for width in (320,390,768,1440):
            viewer.set_viewport_size({"width":width,"height":850})
            for destination, heading in ((url+"/#timeline","Timeline Besar"),(rundown_url,"Rundown Detail"),(checklist_url,"Checklist Persiapan")):
                viewer.goto(destination)
                expect(viewer.get_by_role("heading",name=heading,exact=True)).to_be_visible()
                assert viewer.evaluate("document.documentElement.scrollWidth <= innerWidth"), (width,destination)
        viewer.set_viewport_size({"width": 320, "height": 780})
        picker = viewer.get_by_role("button", name="Kegiatan", exact=False)
        picker.press("Enter")
        choices = viewer.get_by_role("dialog", name="Pilih kegiatan")
        selected = choices.get_by_role("button", name="Roket · uji antarmuka", exact=False)
        expect(selected).to_have_attribute("aria-current", "true")
        expect(selected.locator("..")).to_have_css("border-top-width", "1px")
        viewer.keyboard.press("Escape")
        expect(picker).to_be_focused()
        picker.click()
        choices.get_by_role("button", name="Semua kegiatan", exact=True).click()
        expect(choices).to_have_count(0)
        expect(viewer).to_have_url(url+"/#checklist")
        expect(picker).to_have_text("Semua kegiatan")
        picker.click()
        selected.click()
        expect(viewer).to_have_url(checklist_url)
        expect(viewer.get_by_text("Sarung tangan UI")).to_be_visible()
        if os.environ.get("ACARAKU_TEST_SCREENSHOTS"):
            directory=Path(os.environ["ACARAKU_TEST_SCREENSHOTS"])
            directory.mkdir(parents=True,exist_ok=True)
            page.goto(url+"/#timeline")
            expect(page.get_by_role("heading",name="Timeline Besar",exact=True)).to_be_visible()
            page.screenshot(path=directory/"timeline-desktop.png")
            editor.goto(rundown_url)
            expect(editor.get_by_role("heading",name="Rundown Detail")).to_be_visible()
            editor.screenshot(path=directory/"rundown-hp.png")
        page.goto(url+"/#akun")
        page.get_by_role("button", name="Keluar", exact=True).click()
        expect(page.get_by_role("heading", name="Masuk ke AcaraKu KKN")).to_be_visible()
        assert page.request.get(url+"/api/me").status==401
        assert not errors, errors
        browser.close()


def run():
    python = os.environ.get("ACARAKU_SERVER_PYTHON", sys.executable)
    with tempfile.TemporaryDirectory() as temporary:
        env = dict(os.environ, ACARAKU_DB=str(Path(temporary)/"browser.sqlite3"))
        seed = subprocess.check_output([python,"manage.py","seed","--demo"],env=env,text=True)
        credentials = {line.split()[0]:line.split(": ",1)[1] for line in seed.splitlines() if "password sementara:" in line}
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        url=f"http://127.0.0.1:{port}"
        server = subprocess.Popen([python,"manage.py","serve","--port",str(port)],env=env,stdout=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try:
                    with urllib.request.urlopen(url,timeout=1):
                        break
                except OSError:
                    time.sleep(.06)
            else:
                raise RuntimeError("Server uji tidak siap.")
            browser_test(url, credentials)
        finally:
            server.terminate()
            try:
                server.wait(5)
            except subprocess.TimeoutExpired:
                server.kill()
        print("Lulus: alur tiga peran, rundown, checklist, dan lebar 320/390/768/1440 px.")


if __name__=="__main__":
    run()
