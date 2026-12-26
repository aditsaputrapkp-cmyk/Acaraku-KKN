import argparse
import os
import sqlite3
from pathlib import Path

from app import DEFAULT_DB, backup_database, configured_temporary_password, create_app, seed_database


def main():
    parser = argparse.ArgumentParser(description="Jalankan atau siapkan AcaraKu KKN.")
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("seed")
    setup.add_argument("--demo", action="store_true")
    setup.add_argument("--nama")
    setup.add_argument("--username")
    backup = commands.add_parser("backup", help="Simpan salinan database untuk migrasi atau pemulihan.")
    backup.add_argument("--output", required=True, type=Path)
    serve = commands.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", default=os.environ.get("PORT", "8000"), type=int)
    args = parser.parse_args()
    database = os.environ.get("ACARAKU_DB", str(DEFAULT_DB))
    if args.command == "seed":
        try:
            initial_password = configured_temporary_password()
            accounts = seed_database(database, args.demo, args.nama, args.username)
        except ValueError as error:
            parser.error(str(error))
        if not accounts:
            print("Data awal sudah tersedia. Akun lama tidak ditimpa.")
        for username, password, role in accounts:
            display_password = "dari konfigurasi" if initial_password else password
            print(f"{username} ({role}) — password sementara: {display_password}")
        if accounts:
            print("Password sementara wajib diganti saat login pertama.")
    elif args.command == "backup":
        try:
            backup_database(database, args.output)
        except FileExistsError:
            parser.error("File tujuan sudah ada. Pilih nama backup baru.")
        except (OSError, sqlite3.Error, ValueError) as error:
            parser.error(str(error))
        print(f"Backup tersimpan di {args.output.resolve()}")
    else:
        from waitress import serve as run
        if not 1 <= args.port <= 65535:
            parser.error("Port harus berada di rentang 1–65535.")
        app = create_app({"DATABASE": database})
        print(f"AcaraKu KKN tersedia di http://{args.host}:{args.port}", flush=True)
        run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
