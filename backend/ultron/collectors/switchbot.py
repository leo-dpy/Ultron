"""Domotique : SwitchBot Open API v1.1 (jeton + secret saisis sur le homelab uniquement).

Ruban LED et ampoule : état réel. Clim, chauffage, TV : télécommandes IR, état supposé.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
import uuid

import httpx

from .. import config, db
from . import Donnee, obtenir

API = "https://api.switch-bot.com/v1.1"
COULEURS = {"blanc": "255:255:255", "rouge": "255:0:0", "vert": "0:255:0",
            "bleu": "0:0:255", "jaune": "255:200:0", "violet": "160:0:255"}
# Appareils de Léo : clé -> (nom affiché, type, couleur de tuile)
APPAREILS = {
    "led": ("Ruban LED", "lumiere", "#FF3B47"),
    "ampoule": ("Ampoule", "lumiere", "#FBBF24"),
    "clim": ("Clim", "ir", "#60A5FA"),
    "chauffage": ("Chauffage", "ir", "#FB923C"),
    "tv": ("TV", "ir", "#ECEEF1"),
}
# Mots qui identifient chaque appareil dans la liste SwitchBot (nom donné dans l'app)
INDICES = {"led": ("led", "ruban", "strip"), "ampoule": ("ampoule", "bulb", "lampe"),
           "clim": ("clim", "air", "ac"), "chauffage": ("chauff", "heat"), "tv": ("tv", "télé", "tele")}


def configure() -> bool:
    return bool(config.SWITCHBOT_TOKEN and config.SWITCHBOT_SECRET)


def _entetes() -> dict:
    t = str(int(time.time() * 1000))
    nonce = uuid.uuid4().hex
    sign = base64.b64encode(hmac.new(config.SWITCHBOT_SECRET.encode(), f"{config.SWITCHBOT_TOKEN}{t}{nonce}".encode(),
                                     hashlib.sha256).digest()).decode()
    return {"Authorization": config.SWITCHBOT_TOKEN, "sign": sign, "t": t, "nonce": nonce,
            "Content-Type": "application/json; charset=utf8"}


def _req(methode: str, chemin: str, json: dict | None = None) -> dict:
    with httpx.Client(timeout=8) as c:
        r = c.request(methode, API + chemin, headers=_entetes(), json=json)
        r.raise_for_status()
        d = r.json()
        if d.get("statusCode") != 100:
            raise RuntimeError(d.get("message", "erreur SwitchBot"))
        return d.get("body", {})


def liste() -> Donnee:
    """Associe les appareils SwitchBot (physiques + IR) aux clés d'Ultron."""
    if not configure():
        return Donnee(None, "SwitchBot", "", False, erreur="SwitchBot non configuré")

    def charger() -> dict:
        b = _req("GET", "/devices")
        trouves: dict[str, dict] = {}
        for d in b.get("deviceList", []) + b.get("infraredRemoteList", []):
            nom = (d.get("deviceName") or "").lower()
            for cle, mots in INDICES.items():
                if cle not in trouves and any(m in nom for m in mots):
                    trouves[cle] = {"id": d["deviceId"], "type": d.get("deviceType") or d.get("remoteType", "")}
        trouves["_noms"] = [d.get("deviceName", "") for d in b.get("deviceList", []) + b.get("infraredRemoteList", [])]
        return trouves
    return obtenir("switchbot:liste", 3600, "SwitchBot", charger)


def diagnostic() -> str:
    """Erreur SwitchBot lisible, sinon rien."""
    if not configure():
        return ""
    l = liste()
    if not l.ok:
        return f"SwitchBot ne répond pas : {l.erreur}"
    return ""


def etat_lumiere(cle: str) -> dict | None:
    l = liste()
    if not l.ok or cle not in l.valeur:
        return None
    try:
        b = _req("GET", f"/devices/{l.valeur[cle]['id']}/status")
        return {"allume": b.get("power") == "on", "couleur": b.get("color", "")}
    except Exception:  # noqa: BLE001
        return None


def etats() -> dict[str, dict]:
    """État de chaque appareil : réel pour LED/ampoule, supposé (dernier ordre) pour l'IR."""
    from . import tapo
    memo = {r["cle"]: r for r in db.rows("SELECT * FROM appareils")}
    lampes = tapo.etats() if tapo.configure() else {}
    out = {}
    for cle, (nom, typ, coul) in APPAREILS.items():
        if cle in tapo.LAMPES:
            reel = lampes.get(cle)
        else:
            reel = etat_lumiere(cle) if typ == "lumiere" and configure() else None
        m = memo.get(cle, {})
        out[cle] = {"cle": cle, "nom": nom, "type": typ, "teinte": coul,
                    "allume": reel["allume"] if reel else bool(m.get("allume")),
                    "couleur": (reel or {}).get("couleur") or m.get("couleur", ""), "reel": reel is not None}
    return out


def commander(cle: str, action: str, couleur: str = "") -> str:
    """Envoie un ordre. Retourne un message lisible. Lève une erreur si impossible."""
    if cle not in APPAREILS:
        raise ValueError("appareil inconnu")
    from . import tapo
    if cle in tapo.LAMPES:
        if not tapo.configure():
            raise RuntimeError("Tapo non configuré (email et mot de passe à saisir sur le homelab)")
        if action == "couleur" and couleur not in tapo.TEINTES:
            raise ValueError("couleur inconnue")
        tapo.commander(cle, action, couleur)
        allume = action != "off"
        db.run("INSERT OR REPLACE INTO appareils (cle, allume, couleur, maj_le) VALUES (?,?,?,?)",
               cle, int(allume), couleur or (db.row("SELECT couleur FROM appareils WHERE cle=?", cle) or {}).get("couleur", ""),
               db.now_iso())
        nom = APPAREILS[cle][0]
        return f"{nom} en {couleur}" if action == "couleur" else f"{nom} {'allumée' if allume else 'éteinte'}"
    if not configure():
        raise RuntimeError("SwitchBot non configuré (jeton et secret à saisir sur le homelab)")
    l = liste()
    if not l.ok or cle not in l.valeur:
        raise RuntimeError(f"{APPAREILS[cle][0]} introuvable dans SwitchBot")
    dev = l.valeur[cle]["id"]
    if action == "couleur":
        rgb = COULEURS.get(couleur)
        if not rgb:
            raise ValueError("couleur inconnue")
        _req("POST", f"/devices/{dev}/commands", {"command": "setColor", "parameter": rgb, "commandType": "command"})
        _req("POST", f"/devices/{dev}/commands", {"command": "turnOn", "parameter": "default", "commandType": "command"})
        allume = True
    else:
        allume = action == "on"
        _req("POST", f"/devices/{dev}/commands",
             {"command": "turnOn" if allume else "turnOff", "parameter": "default", "commandType": "command"})
    db.run("INSERT OR REPLACE INTO appareils (cle, allume, couleur, maj_le) VALUES (?,?,?,?)",
           cle, int(allume), couleur or (db.row("SELECT couleur FROM appareils WHERE cle=?", cle) or {}).get("couleur", ""),
           db.now_iso())
    nom = APPAREILS[cle][0]
    if action == "couleur":
        return f"{nom} en {couleur}"
    return f"{nom} : signal {'On' if allume else 'Off'} envoyé" if APPAREILS[cle][1] == "ir" else f"{nom} {'allumée' if allume else 'éteinte'}"
