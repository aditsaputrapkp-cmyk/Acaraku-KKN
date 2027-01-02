# AcaraKu KKN

Website divisi acara KKN Desa Merak Belantung, 10–25 Januari 2027, termasuk Hari 0 keberangkatan. Flask menjalankan aplikasi, dengan SQLite lokal untuk pengembangan dan Turso untuk penyimpanan saat deploy di Vercel. Antarmuka, font, ikon, dan foto kelompok tersedia di `static/`.

## Jalankan di Windows PowerShell

Jalankan dari folder yang berisi `manage.py`. Gunakan Python 3.13, atau Python 3.11–3.12 untuk pengembangan lokal. Contoh berikut membuat database demo tersendiri.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:ACARAKU_DB = ".\instance\demo.sqlite3"
.\.venv\Scripts\python.exe manage.py seed --demo
.\.venv\Scripts\python.exe manage.py serve
```

Buka [http://127.0.0.1:8000](http://127.0.0.1:8000). Untuk membuka database tim yang sudah ada, pilih `instance/acarakukkn.sqlite3` melalui `ACARAKU_DB` dan langsung jalankan `manage.py serve`.

## Jalankan di macOS atau Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export ACARAKU_DB=instance/demo.sqlite3
.venv/bin/python manage.py seed --demo
.venv/bin/python manage.py serve
```

## Akun demo

| Username | Peran |
| --- | --- |
| `admin.demo` | Admin |
| `acara.demo` | Anak Acara |

Atur `ACARAKU_TEMP_PASSWORD` di lingkungan proses atau pengaturan Production Vercel untuk memakai satu password sementara saat seed, membuat akun, dan mereset akun. Saat variabel belum diisi, seed menampilkan password acak sekali di terminal dan Admin mengisi password sementara melalui **Kelola Akun**. Pengguna wajib menggantinya saat login pertama. Menjalankan seed lagi tidak menimpa akun lama.

Untuk menerapkan nilai konfigurasi pada akun yang masih memakai password sementara, masuk sebagai Admin lalu pilih **Kelola Akun → Terapkan password sementara**. Akun yang sudah mengganti password tetap memakai password mereka sendiri.

Peran akun yang tersedia adalah **Admin**, **Anak Acara**, dan **PJ Proker**. Pengunjung memilih **Lihat Jadwal** di halaman masuk untuk membaca timeline, rundown, dan checklist tanpa akun. Akses baca ini tersedia bagi siapa pun yang bisa membuka situs. Catatan internal, riwayat perubahan, dan Kelola Akun memerlukan login.

## Siapkan repositori

Root repo adalah folder yang berisi `manage.py`. Git memakai `.gitignore` untuk mengecualikan database operasional, backup, `.env`, dan virtual environment. Data awal jadwal dan foto kelompok ikut dalam repo dan tersedia melalui situs. [Repositori AcaraKu KKN](https://github.com/aditsaputrapkp-cmyk/Acaraku-KKN)

```sh
git add -- README.md
git commit -m "Perbarui panduan AcaraKu"
git push origin main
```

Gunakan pola ini untuk satu file per commit. Ganti nama file dan pesan commit sesuai perubahan.

## Deploy di Vercel

1. Buat backup terbaru dari database tim dengan `manage.py backup --output backups/vercel-acarakukkn.sqlite3`. Gunakan `ACARAKU_DB` yang menunjuk ke database tim. Backup membawa akun dan jadwal tanpa sesi login lama.
2. Buat database **libSQL** di Turso dari file backup dengan perintah berikut. Jalankan Turso CLI yang sudah login, misalnya dari WSL jika proyek ada di Windows. Sesuaikan nama database jika perlu. [Panduan impor SQLite Turso](https://docs.turso.tech/cli/db/create)

```sh
turso db create acaraku-kkn --from-file ./backups/vercel-acarakukkn.sqlite3
turso db show acaraku-kkn --url
turso db tokens create acaraku-kkn
```

3. Impor repo dari GitHub di Vercel. Pilih root repo dan preset **Flask**. Gunakan pengaturan build default. `wsgi.py` adalah entrypoint aplikasi Vercel dan `.python-version` memilih Python 3.13. [Panduan Flask di Vercel](https://vercel.com/docs/frameworks/backend/flask)
4. Di **Settings → Environment Variables**, masukkan URL dari Turso sebagai `TURSO_DATABASE_URL` dan token sebagai `TURSO_AUTH_TOKEN` untuk **Production**. Simpan token di pengaturan Vercel. Untuk Preview, gunakan database uji tersendiri bila diperlukan.
5. Klik **Deploy**. Buka `<domain>/healthz` dan pastikan status `ok`, lalu uji **Lihat Jadwal**, login akun tim, dan unduhan PDF. Pengguna login kembali setelah migrasi.

## Jalankan dengan Docker Compose

1. Jalankan `docker compose build` dari root repo.
2. Untuk database baru, buat akun admin pertama dengan perintah di bawah. Simpan password sementara dari terminal dan ganti saat login pertama. Untuk membawa akun dan perubahan dari database tim, ikuti langkah **Pindahkan database tim** sebagai gantinya.
3. Jalankan `docker compose up -d`. Cek `docker compose ps` dan buka [http://127.0.0.1:8000/healthz](http://127.0.0.1:8000/healthz). Jadwal awal dimuat otomatis pada database baru.

```sh
docker compose run --rm acaraku python manage.py seed --nama "Nama koordinator" --username koordinator.acara
```

Compose menyimpan SQLite di volume `acaraku-data`. Gunakan satu instans dan pasang reverse proxy HTTPS di depan port lokal. Salin `.env.example` menjadi `.env`, lalu setel `ACARAKU_HTTPS=1` saat URL tim sudah memakai HTTPS. Jika port 8000 sedang digunakan, atur `ACARAKU_WEB_PORT` ke port lain dan arahkan reverse proxy ke port itu.

Untuk platform yang menjalankan Dockerfile langsung, pasang penyimpanan persisten di `/data` yang dapat ditulis oleh UID `10001`, lalu jalankan satu replika. Container mendengarkan `0.0.0.0` pada `PORT`, dengan default `8000`. Gunakan `/healthz` untuk pengecekan kesehatan. Jika platform menjalankan Python langsung, instal `requirements.txt`, arahkan `ACARAKU_DB` ke volume persisten, lalu pakai `python manage.py serve --host 0.0.0.0` sebagai perintah start.

### Pindahkan database tim

Jalankan dari proyek lokal. Jika `ACARAKU_DB` sedang menunjuk ke demo, arahkan dulu ke database tim. Simpan dan pindahkan hasil backup lewat jalur privat. Backup mempertahankan akun, PJ, jadwal, dan perubahan tim. Pengguna login kembali setelah migrasi.

```powershell
$env:ACARAKU_DB = ".\instance\acarakukkn.sqlite3"
.\.venv\Scripts\python.exe manage.py backup --output .\backups\acarakukkn.sqlite3
```

Pada server, simpan backup di folder `backups/` yang berada di root repo. Jalankan perintah Bash berikut setelah build untuk mengisi volume baru sebelum menjalankan `docker compose up -d`.

```sh
docker compose run --rm -T acaraku sh -c '
  set -eu
  umask 077
  snapshot=$(mktemp)
  trap "rm -f \"$snapshot\"" EXIT
  cat > "$snapshot"
  ACARAKU_DB="$snapshot" python manage.py backup --output /data/acarakukkn.sqlite3
' < backups/acarakukkn.sqlite3
```

Perintah backup menolak tujuan yang sudah berisi file. Untuk pemulihan, arahkan proses ke volume baru agar database sebelumnya tersedia sebagai cadangan.

## Pengaturan

| Pengaturan | Nilai |
| --- | --- |
| `ACARAKU_DB` | Lokasi file SQLite. Default `instance/acarakukkn.sqlite3`. |
| `ACARAKU_HTTPS` | Setel `1` saat memakai HTTPS agar cookie hanya dikirim lewat HTTPS. |
| `PORT` | Port proses Waitress. Default `8000`. Opsi `--port` dapat menentukan port lain. |
| `ACARAKU_WEB_PORT` | Port lokal yang dipetakan Compose ke port `8000` di dalam container. |

Password di-hash dengan bcrypt. Database menyimpan hash token sesi, sedangkan browser menyimpan token di cookie HttpOnly. Reset password dan perubahan status/peran akun menutup sesi aktif akun terkait. API memeriksa hak akses setiap operasi. Kegagalan login dibatasi selama 15 menit. Riwayat mencatat aksi, data yang diubah, akun pengubah dan waktu, termasuk tindakan penghapusan.

## Alur demo

1. Masuk sebagai Admin. Ganti password sementara dan buka **Akun → Kelola Akun**. Tambah akun Anak Acara atau PJ Proker sesuai kebutuhan.
2. Masuk sebagai Anak Acara. Buka **Timeline Besar**, pilih hari, dan tambah kegiatan terkait Rocket Stove. Dari kartu kegiatan, buka **Rundown Detail** dan pilih **Buat Rundown**. Urutan sesi mengikuti jamnya. Untuk mengurutkan ulang, ubah jam sesi. Bila ada tumpang tindih, formulir meminta konfirmasi sebelum menyimpan.
3. Buat dua sesi. Geser kegiatan ke hari atau jam lain dari **Edit kegiatan**. Tanggal rundown mengikuti tanggal kegiatan, dan perubahan jam mulai menggeser semua jam sesi dengan selisih yang sama.
4. Tambahkan barang lewat **Checklist**, tentukan PJ bila tersedia, dan centang barang. Pilih akun pada kolom **Akun penanggung jawab** agar tugas muncul di **Akun → Tugas saya**.
5. Tambah **Catatan & Kendala** dari Rundown Detail. Buka **Lihat Jadwal** dari halaman masuk untuk mencoba tampilan anggota dengan akses baca.

Setelah login, buka lonceng **Notifikasi** untuk melihat perubahan jadwal dan pengingat kegiatan dalam 24 jam. Status baca disimpan di browser yang dipakai. Pilih **Unduh Timeline** atau **Unduh Rundown** untuk menyimpan PDF atau CSV. Unduhan bisa dipakai tanpa login dan mengikuti filter Timeline atau kegiatan yang sedang dibuka.

### Pengingat H-1 proker

Semua anggota yang sudah login mendapat pengingat untuk setiap kegiatan yang memiliki **Fokus proker**. Misalnya, untuk proker Rabu pukul 14.00 WIB, pengingat H-1 muncul mulai Selasa pukul 14.00 WIB. Dasbor menampilkan pengingat H-1 yang belum dibaca. Buka lonceng **Notifikasi** untuk melihat semuanya. Ketuk pengingat untuk membuka rundown. Setelah tengah malam, keterangan berubah menjadi **Hari ini** sampai kegiatan dimulai.

Saat tab aktif, AcaraKu memeriksa notifikasi ketika dibuka, setiap 30 detik, dan saat kembali ke tab. Suara aktif secara default. Jika browser menunggu interaksi, ketuk halaman atau pilih **Coba suara** di menu **Notifikasi**. Pengingat H-1 yang belum dibaca juga bisa berbunyi saat login. Beberapa pengingat yang datang bersamaan berbunyi sekali. Browser menyimpan pengingat yang sudah berbunyi per akun agar memuat ulang halaman tidak mengulang bunyi.

Pilih **Suara aktif** untuk membisukan bunyi di browser tersebut. Pengingat visual tetap muncul. Perubahan jadwal dan rundown tetap memiliki bunyi, sedangkan checklist memakai notifikasi visual. Saat tab ditutup, tidak ada bunyi atau notifikasi sistem.

## Data awal dan keputusan yang masih terbuka

Timeline Besar memakai sheet **Timeline Baru (Rapi)** dari `Time Line.xlsx`. Rincian sesi memakai sheet **RundDown**. Data awal tersimpan di `data/jadwal.json` dan perubahan lewat aplikasi tersimpan di SQLite.

- **Hari 0, 10 Januari**, berisi sowan dan briefing. Jam mengikuti rentang sementara di sumber dan belum masuk total durasi tercatat.
- **13 Januari** menampilkan satu blok **14.00–17.00** untuk Hair Oil dan DAGUSIBU pada Timeline Besar. Jam terperinci tersedia di rundown masing-masing.
- **22 Januari** memuat dua rentang waktu untuk draf laporan dan penyiapan plakat. **23 Januari** memuat dua rentang untuk pemaparan proker. Pembagian detail tiap shift belum dirinci di sheet.
- **25 Januari** berisi penutupan formal 13.00–16.00 dan malam keakraban 19.00–21.30. Kolom durasi memasukkan kedua blok ke total 90 jam, sementara uraian menyebut blok malam di luar hitungan. Jika blok malam dikeluarkan, total blok di Timeline Besar berjumlah 87 jam 30 menit, termasuk jeda 15 menit di blok 13 Januari. Jam dan tempat hari terakhir mengikuti hasil koordinasi.
- Revisi jadwal dijalankan satu kali pada database lama. Pembaruan memakai tanggal dan nama kegiatan, mempertahankan identitas kegiatan dan hanya mengganti kolom yang masih sama dengan data awal sebelumnya.
- **Rocket Stove dan Narkoba** belum mempunyai rundown. PJ, target penyusunan, dan tempat yang belum pasti tetap kosong. Checklist diisi tim per kegiatan sesuai daftar barang yang dikonfirmasi.
- Label seperti MC atau Pemateri dari workbook dipertahankan sebagai teks PJ. Penugasan akun tim tersimpan di database operasional.

## Struktur proyek dan desain

- `app.py` dan `schema.sql` memuat API, validasi, autentikasi, data dan audit.
- `exports.py` menangani unduhan PDF dan CSV.
- `manage.py` menangani seed akun, backup, dan startup server.
- `data/jadwal.json` memuat data awal dari workbook.
- `static/` memuat antarmuka, font lokal, ikon dan token **Papan Rundown Posko**. Pertahankan garis waktu vertikal, label warna proker, Fraunces untuk judul, dan Plus Jakarta Sans untuk antarmuka.
- `tests/` memuat pengujian alur API dan browser.
- `wsgi.py`, `turso_db.py`, dan `vercel.json` menghubungkan Vercel ke database Turso.
- `Dockerfile` dan `compose.yaml` memuat konfigurasi Docker untuk penggunaan lokal atau server sendiri.

## Jalankan pengujian

Jalankan dari direktori proyek setelah dependensi dipasang.

```bash
python -m unittest discover -s tests -v
python -m pip install playwright
python -m playwright install chromium
python tests/browser_smoke.py
```

Tes memakai database sementara yang terpisah dari database operasional. Uji API meliputi akses akun dan pengunjung, rotasi password, akun nonaktif, validasi, audit, pergeseran rundown, dan checklist. Uji browser meliputi pengelolaan akun, alur Anak Acara, akses tanpa login, serta pengecekan lebar 320, 390, 768, dan 1440 px.
