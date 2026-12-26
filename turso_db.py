import os
import sqlite3
from urllib.parse import urlsplit

import libsql


def _execute(operation, *args):
    try:
        return operation(*args)
    except (libsql.Error, ValueError) as error:
        message = str(error)
        if "SQLITE_CONSTRAINT" in message or "constraint failed" in message.lower():
            raise sqlite3.IntegrityError("Perubahan bertentangan dengan batasan database Turso.") from None
        raise sqlite3.OperationalError("Operasi database Turso gagal.") from None


class _Row(dict):
    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return tuple(self.values())[key]
        return super().__getitem__(key)


class _Cursor:
    def __init__(self, cursor):
        self.cursor = cursor
        self.columns = tuple(column[0].lower() for column in cursor.description or ())
        self.lastrowid = cursor.lastrowid

    def fetchone(self):
        values = _execute(self.cursor.fetchone)
        return None if values is None else _Row(zip(self.columns, values))

    def fetchall(self):
        return [_Row(zip(self.columns, values)) for values in _execute(self.cursor.fetchall) or ()]

    def __iter__(self):
        return iter(self.fetchall())


class _Connection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, parameters=()):
        return _Cursor(_execute(self.connection.execute, sql, parameters))

    def commit(self):
        _execute(self.connection.commit)

    def rollback(self):
        _execute(self.connection.rollback)

    def close(self):
        self.connection.close()


def connect_libsql(url, token):
    def open_remote():
        return libsql.connect(url, auth_token=token, isolation_level=None)

    db = _Connection(_execute(open_remote))
    try:
        db.execute("PRAGMA foreign_keys = ON")
    except sqlite3.Error:
        db.close()
        raise
    return db


def connect_turso():
    url = os.environ.get("TURSO_DATABASE_URL", "").strip()
    token = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
    try:
        target = urlsplit(url)
        valid = target.scheme in {"libsql", "https"} and target.hostname and not target.username and not target.query
    except ValueError:
        valid = False
    if not valid or not token:
        raise sqlite3.OperationalError("Atur TURSO_DATABASE_URL dan TURSO_AUTH_TOKEN di Vercel.")
    return connect_libsql(url, token)
