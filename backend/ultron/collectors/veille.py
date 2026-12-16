"""Veille cyber : CERT-FR (flux RSS) et CISA KEV (failles exploitées activement)."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import httpx

from . import UA, Donnee, get_json, obtenir

CERT_FR = "https://www.cert.ssi.gouv.fr/feed/"
KEV = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"


def _cert() -> list[dict]:
    with httpx.Client(timeout=15, headers=UA, follow_redirects=True) as c:
        r = c.get(CERT_FR)
        r.raise_for_status()
    out = []
    for it in ET.fromstring(r.content).iter("item"):
        titre = (it.findtext("title") or "").strip()
        lien = (it.findtext("link") or "").strip()
        try:
            date = parsedate_to_datetime(it.findtext("pubDate") or "").strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            date = ""
        genre = "Alerte" if "-ALE-" in lien.upper() else "Avis" if "-AVI-" in lien.upper() else "Actu"
        out.append({"titre": titre, "lien": lien, "date": date, "genre": genre})
    return sorted(out, key=lambda x: x["date"], reverse=True)[:20]   # le flux mêle mises à jour et nouveautés


def _kev() -> list[dict]:
    d = get_json(KEV, timeout=25)
    lst = sorted(d.get("vulnerabilities", []), key=lambda v: v.get("dateAdded", ""), reverse=True)[:12]
    return [{"cve": v.get("cveID", ""), "produit": f"{v.get('vendorProject', '')} {v.get('product', '')}".strip(),
             "nom": v.get("vulnerabilityName", ""), "date": v.get("dateAdded", ""),
             "rancon": v.get("knownRansomwareCampaignUse") == "Known"} for v in lst]


FLUX_ACTUS = [   # actus cyber et tech (une source en panne est simplement ignorée)
    ("ZATAZ", "https://www.zataz.com/feed/"),
    ("IT-Connect", "https://www.it-connect.fr/feed/"),
    ("Korben", "https://korben.info/feed"),
    ("BleepingComputer", "https://www.bleepingcomputer.com/feed/"),
    ("The Hacker News", "https://feeds.feedburner.com/TheHackersNews"),
]
ATOM = "{http://www.w3.org/2005/Atom}"
PARIS = ZoneInfo("Europe/Paris")


def _un_flux(nom: str, url: str) -> list[dict]:
    with httpx.Client(timeout=12, headers=UA, follow_redirects=True) as c:
        r = c.get(url)
        r.raise_for_status()
    racine, out = ET.fromstring(r.content), []
    for it in list(racine.iter("item")) + list(racine.iter(ATOM + "entry")):
        titre = (it.findtext("title") or it.findtext(ATOM + "title") or "").strip()
        lien = (it.findtext("link") or "").strip()
        if not lien and (l := it.find(ATOM + "link")) is not None:
            lien = l.get("href", "")
        brut = it.findtext("pubDate") or it.findtext(ATOM + "updated") or it.findtext(ATOM + "published") or ""
        try:
            quand = (parsedate_to_datetime(brut).astimezone(PARIS).strftime("%Y-%m-%dT%H:%M") if "," in brut
                     else datetime.fromisoformat(brut.replace("Z", "+00:00")).astimezone(PARIS).strftime("%Y-%m-%dT%H:%M"))
        except (TypeError, ValueError):
            quand = ""
        if titre:
            out.append({"titre": titre, "lien": lien, "quand": quand, "source": nom})
    return out[:10]


def _actus() -> list[dict]:
    from concurrent.futures import ThreadPoolExecutor
    out: list[dict] = []
    with ThreadPoolExecutor(len(FLUX_ACTUS)) as ex:
        for lst in ex.map(lambda f: _sur(f), FLUX_ACTUS):
            out += lst
    if not out:
        raise RuntimeError("aucun flux d'actus joignable")
    return sorted(out, key=lambda x: x["quand"], reverse=True)[:25]


def _sur(f: tuple[str, str]) -> list[dict]:
    try:
        return _un_flux(*f)
    except Exception:  # noqa: BLE001
        return []


def actus() -> Donnee:
    return obtenir("veille:actus", 1800, "flux RSS", _actus)


def cert_fr() -> Donnee:
    return obtenir("veille:certfr", 1800, "CERT-FR", _cert)


def kev() -> Donnee:
    return obtenir("veille:kev", 3 * 3600, "CISA KEV", _kev)
