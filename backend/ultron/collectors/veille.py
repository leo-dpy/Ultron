"""Veille cyber : CERT-FR (flux RSS) et CISA KEV (failles exploitées activement)."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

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


def cert_fr() -> Donnee:
    return obtenir("veille:certfr", 1800, "CERT-FR", _cert)


def kev() -> Donnee:
    return obtenir("veille:kev", 3 * 3600, "CISA KEV", _kev)
