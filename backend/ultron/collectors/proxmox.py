"""Santé du homelab : API Proxmox avec un jeton en LECTURE SEULE (PVE_TOKEN). Lu en direct."""
from __future__ import annotations

import httpx

from .. import config
from . import Donnee, obtenir

NOMS = {"100": "Jellyfin", "101": "Portfolio", "102": "AEGIS", "103": "Groupie Tracker",
        "104": "Power4", "105": "DailyHub", "106": "Ultron"}


def _get(chemin: str) -> object:
    h = {"Authorization": f"PVEAPIToken={config.PVE_TOKEN}"}
    with httpx.Client(timeout=8, verify=config.PVE_VERIFY, headers=h) as c:
        r = c.get(f"{config.PVE_URL}/api2/json{chemin}")
        r.raise_for_status()
        return r.json()["data"]


def etat() -> Donnee:
    if not config.PVE_TOKEN:
        return Donnee(None, "Proxmox", "", False, erreur="jeton Proxmox non configuré")

    def charger() -> dict:
        n = config.PVE_NODE
        st = _get(f"/nodes/{n}/status")
        cts = _get(f"/nodes/{n}/lxc")
        stock = _get(f"/nodes/{n}/storage")
        services = sorted(({"id": str(c["vmid"]), "nom": NOMS.get(str(c["vmid"]), c.get("name", "")),
                            "ok": c.get("status") == "running"} for c in cts), key=lambda x: x["id"])
        disques = [{"nom": s["storage"], "util": s.get("used", 0), "total": s.get("total", 0)}
                   for s in stock if s.get("active") and s.get("total")]
        if any(d["nom"] == "local-lvm" for d in disques):          # « local » est sur le même SSD que local-lvm
            disques = [d for d in disques if d["nom"] != "local"]
        disques.sort(key=lambda d: (d["nom"] != "local-lvm", d["nom"]))   # Disque 1 = SSD, Disque 2 = HDD
        return {
            "cpu": round(st["cpu"] * 100), "coeurs": st.get("cpuinfo", {}).get("cpus"),
            "ram": [st["memory"]["used"], st["memory"]["total"]],
            "disques": disques, "services": services,
            "en_ligne": sum(1 for s in services if s["ok"]), "total": len(services),
        }
    return obtenir("proxmox", 20, "Proxmox", charger)
