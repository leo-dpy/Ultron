"""Configuration lue dans l'environnement (fichier .env du conteneur, jamais dans Git)."""
from __future__ import annotations

import os
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]          # racine du dépôt
MODES_DIR = ROOT / "modes"
FRONTEND = ROOT / "frontend"
CONFIG_DIR = ROOT / "config"


def _load_dotenv(path: Path) -> None:
    """Charge un .env simple (CLE=valeur) sans écraser l'environnement existant."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


DATA_DIR = Path(os.environ.get("ULTRON_DATA", str(ROOT / "data")).strip())
SECRETS = DATA_DIR / "secrets.env"          # liens et clés collés dans Réglages (600, hors Git)


def lire_secrets() -> dict[str, str]:
    out = {}
    if SECRETS.is_file():
        for line in SECRETS.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


os.environ.update({k: v for k, v in lire_secrets().items() if v})   # Réglages > .env

TZ = ZoneInfo(env("ULTRON_TZ", "Europe/Paris"))
DB_PATH = DATA_DIR / "ultron.db"
CV_DIR = DATA_DIR / "profil"

CLAUDE_BIN = env("ULTRON_CLAUDE_BIN", "claude")
CLAUDE_TIMEOUT = int(env("ULTRON_CLAUDE_TIMEOUT", "240"))

# Données externes (toutes optionnelles : sans elles, l'app affiche « indisponible »)
EXCEL_URI = env("EXCEL_URI")
EXCEL_WRITE = env("EXCEL_WRITE", "0") == "1"          # écriture Excel coupée tant que T3 n'est pas validé
ICAL_ECOLE_URL = env("ICAL_ECOLE_URL")
METEO_LAT = float(env("METEO_LAT", "50.6292"))
METEO_LON = float(env("METEO_LON", "3.0573"))
METEO_VILLE = env("METEO_VILLE", "Lille")
ETF_SYMBOL = env("ETF_SYMBOL", "DCAM.PA")
ETF_NOM = env("ETF_NOM", "Amundi PEA Monde MSCI World")
ETF_ISIN = env("ETF_ISIN", "FR001400U5Q4")
PVE_URL = env("PVE_URL", "https://192.168.1.200:8006")
PVE_TOKEN = env("PVE_TOKEN")                         # format : user@realm!nom=uuid (lecture seule)
PVE_NODE = env("PVE_NODE", "homelab")
PVE_VERIFY = env("PVE_VERIFY", "0") == "1"           # certificat autosigné du homelab
SWITCHBOT_TOKEN = env("SWITCHBOT_TOKEN")
SWITCHBOT_SECRET = env("SWITCHBOT_SECRET")

DATA_DIR.mkdir(parents=True, exist_ok=True)
CV_DIR.mkdir(parents=True, exist_ok=True)
