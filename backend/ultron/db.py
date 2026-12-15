"""Accès SQLite : une connexion par appel, schéma créé au démarrage."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from . import config

SCHEMA = Path(__file__).with_name("schema.sql")


def connect(path: Path | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(path or config.DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


@contextmanager
def cx() -> Iterator[sqlite3.Connection]:
    con = connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init() -> None:
    with cx() as con:
        con.executescript(SCHEMA.read_text(encoding="utf-8"))


def rows(sql: str, *args: Any) -> list[dict]:
    with cx() as con:
        return [dict(r) for r in con.execute(sql, args).fetchall()]


def row(sql: str, *args: Any) -> dict | None:
    r = rows(sql, *args)
    return r[0] if r else None


def run(sql: str, *args: Any) -> int:
    with cx() as con:
        cur = con.execute(sql, args)
        return cur.lastrowid or cur.rowcount


def now_local() -> datetime:
    return datetime.now(config.TZ)


def now_iso() -> str:
    return now_local().strftime("%Y-%m-%dT%H:%M:%S")


# --- Cache API -----------------------------------------------------------

def cache_get(cle: str) -> tuple[Any, str] | None:
    r = row("SELECT valeur, recupere_le, expire_le FROM cache WHERE cle = ?", cle)
    if r and r["expire_le"] > time.time():
        return json.loads(r["valeur"]), r["recupere_le"]
    return None


def cache_stale(cle: str) -> tuple[Any, str] | None:
    """Dernière valeur, même périmée (affichée si l'API est en panne, avec sa date)."""
    r = row("SELECT valeur, recupere_le FROM cache WHERE cle = ?", cle)
    return (json.loads(r["valeur"]), r["recupere_le"]) if r else None


def cache_put(cle: str, valeur: Any, ttl: float) -> str:
    quand = now_iso()
    run("INSERT OR REPLACE INTO cache (cle, valeur, recupere_le, expire_le) VALUES (?,?,?,?)",
        cle, json.dumps(valeur, ensure_ascii=False), quand, time.time() + ttl)
    return quand


def reglage(cle: str, defaut: str = "") -> str:
    r = row("SELECT valeur FROM reglages WHERE cle = ?", cle)
    return r["valeur"] if r else defaut


def set_reglage(cle: str, valeur: str) -> None:
    run("INSERT OR REPLACE INTO reglages (cle, valeur) VALUES (?,?)", cle, valeur)
