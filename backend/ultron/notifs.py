"""Notifications sur le téléphone (Web Push), sans Claude.

La paire de clés VAPID est créée par Ultron lui-même au premier lancement, dans son dossier de données
(jamais dans Git, jamais affichée). Le téléphone s'abonne depuis l'appli installée ; Ultron envoie :
- relance à faire aujourd'hui (d'après l'Excel), du lundi au vendredi à 9 h ;
- créneau de recherche de stage / alternance : le lundi à 8 h, un trou d'1 h dans les cours, ajouté en tâche ;
- brief Bourse prêt (après l'appel de 18 h) ;
- un service du homelab qui tombe (ou Proxmox injoignable), et quand il revient ;
- vidange et contrôle technique : 14 jours avant, puis la veille.
"""
from __future__ import annotations

import base64
import json
import logging
from datetime import date, datetime, time, timedelta

from . import config, db

log = logging.getLogger("ultron.notifs")
CLE_PRIVEE = config.DATA_DIR / "vapid_privee.pem"
CONTACT = "mailto:ultron@leodupuy.fr"


def _vapid():
    from py_vapid import Vapid
    if not CLE_PRIVEE.exists():
        v = Vapid()
        v.generate_keys()
        v.save_key(str(CLE_PRIVEE))
        CLE_PRIVEE.chmod(0o600)
    return Vapid.from_file(str(CLE_PRIVEE))


def cle_publique() -> str:
    """Clé publique (base64url) donnée au navigateur pour s'abonner."""
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    brut = _vapid().public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(brut).rstrip(b"=").decode()


def abonner(abo: dict) -> None:
    if not str(abo.get("endpoint", "")).startswith("https://") or not abo.get("keys"):
        raise ValueError("abonnement invalide")
    db.run("INSERT OR REPLACE INTO abonnements (endpoint, cles) VALUES (?,?)", abo["endpoint"], json.dumps(abo["keys"]))


def desabonner(endpoint: str) -> None:
    db.run("DELETE FROM abonnements WHERE endpoint=?", endpoint)


def envoyer(titre: str, texte: str, url: str = "/", tag: str = "") -> int:
    """Envoie à tous les appareils abonnés. Retourne le nombre d'envois réussis."""
    from pywebpush import WebPushException, webpush
    abos = db.rows("SELECT * FROM abonnements")
    if not abos:
        return 0
    _vapid()                                         # crée la clé si besoin
    corps = json.dumps({"titre": titre, "texte": texte, "url": url, "tag": tag or titre}, ensure_ascii=False)
    n = 0
    for a in abos:
        try:
            webpush({"endpoint": a["endpoint"], "keys": json.loads(a["cles"])}, corps,
                    vapid_private_key=str(CLE_PRIVEE), vapid_claims={"sub": CONTACT}, ttl=6 * 3600)
            n += 1
        except WebPushException as e:
            if e.response is not None and e.response.status_code in (404, 410):    # appareil désabonné
                desabonner(a["endpoint"])
            else:
                log.warning("notification refusée : %s", e)
        except Exception:  # noqa: BLE001
            log.exception("notification")
    return n


def _une_fois(cle: str) -> bool:
    """Vrai la première fois pour cette clé (évite d'envoyer deux fois la même chose)."""
    if db.reglage(f"notif:{cle}"):
        return False
    db.set_reglage(f"notif:{cle}", db.now_iso()[:16])
    return True


# --- Ce qui déclenche une notification -----------------------------------------------

def relances_du_jour(maintenant: datetime) -> None:
    if maintenant.weekday() >= 5 or maintenant.hour < 9:
        return
    from . import demandes
    dues = [r for r in demandes.a_relancer() if r["dans"] <= 0]
    if not dues or not _une_fois(f"relances:{maintenant.date()}"):
        return
    noms = ", ".join(r["entreprise"] for r in dues[:3]) + (" …" if len(dues) > 3 else "")
    envoyer("Relance à faire" if len(dues) == 1 else f"{len(dues)} relances à faire", noms, "/", "relances")


def creneau_libre(jour: date, cours: list[dict], debut: int = 9, fin: int = 18) -> tuple[datetime, datetime] | None:
    """Premier trou d'1 h (heure pile, 9 h – 18 h, sans le midi) entre les cours de la journée."""
    pris = [(datetime.fromisoformat(c["debut"][:16]), datetime.fromisoformat((c.get("fin") or c["debut"])[:16])) for c in cours]
    for h in range(debut, fin):
        if h == 12:
            continue
        a, b = datetime.combine(jour, time(h)), datetime.combine(jour, time(h + 1))
        if all(b <= x or a >= y for x, y in pris):
            return a, b
    return None


JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi"]


def creneau_recherche(maintenant: datetime) -> None:
    """Le lundi à partir de 8 h : un créneau d'1 h cette semaine, ajouté en tâche (pas au planning)."""
    if maintenant.weekday() != 0 or maintenant.hour < 8:
        return
    lundi = maintenant.date()
    if db.reglage("notif:creneau") == lundi.isoformat():
        return
    from .collectors import agenda
    jours, _ = agenda.semaine(lundi)
    for j in jours:
        if j["date"] <= lundi:                      # à partir de demain : Léo a le temps de s'organiser
            continue
        c = creneau_libre(j["date"], j["creneaux"])
        if c:
            a, b = c
            lib = f"Recherche de stage / alternance · {JOURS[a.weekday()]} {a:%H} h–{b:%H} h"
            db.run("INSERT INTO taches (libelle, echeance) VALUES (?,?)", lib, JOURS[a.weekday()].capitalize())
            db.set_reglage("notif:creneau", lundi.isoformat())
            envoyer("Créneau pour ta recherche", f"{JOURS[a.weekday()].capitalize()} {a:%H} h–{b:%H} h est libre : ajouté à tes tâches.",
                    "/", "creneau")
            return
    db.set_reglage("notif:creneau", lundi.isoformat())


def bourse_prete(phrase: str) -> None:
    if _une_fois(f"bourse:{db.now_iso()[:10]}"):
        envoyer("Friday · ton PEA aujourd'hui", phrase[:180], "/bourse", "bourse")


def homelab() -> None:
    """Compare l'état du homelab au précédent : prévient quand un service tombe, et quand il revient."""
    if not config.PVE_TOKEN:
        return
    from .collectors import proxmox
    d = proxmox.etat()
    if d.ok and not d.perime:
        actuel = {s["nom"] or s["id"]: s["ok"] for s in d.valeur["services"]}
        actuel["Proxmox"] = True
    else:
        actuel = {"Proxmox": False}
    avant = json.loads(db.reglage("notif:homelab", "{}") or "{}")
    db.set_reglage("notif:homelab", json.dumps(dict(avant, **actuel) if not actuel.get("Proxmox") else actuel))
    if not avant:
        return                                       # premier passage : on mémorise seulement
    tombes = [n for n, ok in actuel.items() if not ok and avant.get(n, True)]
    revenus = [n for n, ok in actuel.items() if ok and avant.get(n) is False]
    if tombes:
        envoyer("Homelab : service arrêté" if len(tombes) == 1 else "Homelab : services arrêtés",
                ", ".join(tombes) + (" ne répond plus." if tombes == ["Proxmox"] else " ne tourne plus."), "/", "homelab")
    if revenus:
        envoyer("Homelab : de retour", ", ".join(revenus) + " fonctionne de nouveau.", "/", "homelab")


def entretien(maintenant: datetime) -> None:
    """Vidange, contrôle technique : 14 jours avant, puis la veille (à partir de 9 h)."""
    if maintenant.hour < 9:
        return
    from .pages import trajets
    for e in trajets.entretien():
        if e["dans"] in (14, 1) and _une_fois(f"entretien:{e['cle']}:{e['date']}:{e['dans']}"):
            envoyer(f"{e['nom']} à prévoir", "Demain." if e["dans"] == 1 else "Dans 14 jours.", "/trajets", f"entretien-{e['cle']}")


def verifier() -> None:
    """Appelé par le préchauffage (toutes les 4 min)."""
    n = db.now_local()
    for f in (relances_du_jour, creneau_recherche, entretien):
        try:
            f(n)
        except Exception:  # noqa: BLE001
            log.exception("notification %s", f.__name__)
    try:
        homelab()
    except Exception:  # noqa: BLE001
        log.exception("notification homelab")
    db.run("DELETE FROM reglages WHERE cle LIKE 'notif:relances:%' AND cle < ?", f"notif:relances:{n.date() - timedelta(days=7)}")
    db.run("DELETE FROM reglages WHERE cle LIKE 'notif:bourse:%' AND cle < ?", f"notif:bourse:{n.date() - timedelta(days=7)}")
