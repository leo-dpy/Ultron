"""Données d'exemple pour vérifier l'affichage hors du homelab (les API y sont bloquées).

N'est jamais utilisé en production : seulement par les tests et les captures.
"""
from __future__ import annotations

import json
from datetime import timedelta

from ultron import db
from ultron.collectors import agenda

AN = 10 * 365 * 86400


def eq(nom, court, abbr, coul, score="", gagnant=False, dom=True, eid="1"):
    return {"id": eid, "nom": nom, "court": court, "abbr": abbr, "couleur": coul, "logo": "", "score": score,
            "gagnant": gagnant, "forme": "", "domicile": dom}


def match(mid, ligue, jour, h, d, e, etat="pre", suivi=True):
    return {"id": mid, "ligue": ligue, "ligue_nom": ligue, "debut": f"{jour.isoformat()}T{h}:00+01:00", "dom": d, "ext": e,
            "etat": etat, "statut": "FT" if etat == "post" else "", "suivi": suivi}


def seed() -> None:
    db.init()
    with db.cx() as con:
        for t in ("cache", "taches", "entreprises", "excel_lecture", "messages", "avis"):
            con.execute(f"DELETE FROM {t}")
    auj = db.now_local().date()
    put = lambda k, v: db.cache_put(k, v, AN)  # noqa: E731
    put("meteo", {"ville": "Lille", "temp": 6, "vent": 14, "ciel": "Couvert", "icone": "pluie",
                  "demain": {"min": 2, "max": 7, "ciel": "Averses", "pluie": 70}})
    pts = [[f"{d:02d}/11", 5.4 + 0.02 * ((d * 7) % 11)] for d in range(15, 31)] + [[f"{d:02d}/12", 5.55 + 0.015 * ((d * 5) % 9)] for d in range(1, 16)]
    put("yahoo:DCAM.PA:1M", {"symbole": "DCAM.PA", "nom": "Amundi PEA Monde (MSCI World) UCITS ETF", "devise": "EUR",
                             "prix": 5.62, "variation": 3.1, "maj": "15/12 17:35", "points": pts})
    for per, n in (("1J", 30), ("1S", 40), ("6M", 26), ("1A", 52)):
        put(f"yahoo:DCAM.PA:{per}", {"symbole": "DCAM.PA", "nom": "Amundi PEA Monde (MSCI World) UCITS ETF", "devise": "EUR",
                                    "prix": 5.62, "variation": -0.8 if per == "1J" else 6.4, "maj": "15/12 17:35",
                                    "points": [[f"p{i}", 5.6 + 0.04 * ((i * 7) % 5) - 0.002 * i] for i in range(n)]})
    put("yahoo:news:DCAM.PA", [{"titre": f"Titre d'actualité {i}", "lien": "https://example.com", "source": "Reuters",
                               "date": "15/12 16:20"} for i in range(1, 8)])
    put("proxmox", {"cpu": 12, "coeurs": 4, "ram": [7.1e9, 16.7e9],
                    "disques": [{"nom": "local-lvm", "util": 95e9, "total": 256e9}, {"nom": "hdd", "util": 0.7e12, "total": 1e12}],
                    "services": [{"id": str(i), "nom": n, "ok": True} for i, n in
                                 zip(range(100, 107), ["Jellyfin", "Portfolio", "AEGIS", "Groupie Tracker", "Power4", "DailyHub", "Ultron"])],
                    "en_ligne": 7, "total": 7})
    lil, om = eq("Lille", "Lille", "LIL", "#E2231A", eid="166"), eq("Marseille", "Marseille", "OM", "#2FAEE0", dom=False, eid="176")
    psg, rcl = eq("Paris Saint-Germain", "PSG", "PSG", "#3A6FD8", eid="160"), eq("Lens", "Lens", "RCL", "#F5C400", dom=False, eid="175")
    asm, ol = eq("Monaco", "Monaco", "ASM", "#E2001A", eid="174"), eq("Lyon", "Lyon", "OL", "#3A6FD8", dom=False, eid="167")
    j1, j2, j4 = auj + timedelta(days=1), auj + timedelta(days=3), auj + timedelta(days=4)
    l1 = [match("401", "fra.1", j1, "21:00", lil, om), match("402", "fra.1", j2, "21:00", psg, rcl), match("403", "fra.1", j4, "20:45", asm, ol)]
    for k in range(15):
        j = auj + timedelta(days=k)
        for lg in ("fra.1", "eng.1", "esp.1", "ger.1", "uefa.champions", "uefa.europa", "uefa.europa.conf", "ita.1"):
            put(f"espn:sb:{lg}:{j:%Y%m%d}", [])
        put(f"espn:sb:all:{j:%Y%m%d}", [])
    for m in l1:
        k = f"espn:sb:fra.1:{m['debut'][:10].replace('-', '')}"
        put(k, (db.cache_get(k) or ([], ""))[0] + [m])
    liv, mci = eq("Liverpool", "Liverpool", "LIV", "#C8102E", eid="364"), eq("Manchester City", "Man City", "MCI", "#6CABDD", dom=False, eid="382")
    put(f"espn:sb:eng.1:{j1:%Y%m%d}", [match("501", "eng.1", j1, "17:30", liv, mci)])
    mam = eq("Mamelodi Sundowns", "Sundowns", "MAM", "#F5C400", dom=False, eid="9001")
    put(f"espn:sb:all:{auj:%Y%m%d}", [match("901", "", auj, "18:00", psg, mam),                    # coupe hors liste, PSG suivi
                                      match("902", "", auj, "21:00", eq("Real Betis", "Betis", "BET", "#00954C"), mam, suivi=False)])
    put("espn:lg:901", {"slug": "fifa.intercontinental_cup", "nom": "Intercontinental Cup"})
    put("espn:lg:902", {"slug": "esp.copa_del_rey", "nom": "Copa del Rey"})
    tab = [("Paris Saint-Germain", "PSG", 35, "+19", "Champions League"), ("Marseille", "Marseille", 27, "+11", "Champions League"),
           ("Lens", "Lens", 26, "+8", "Champions League"), ("Lille", "Lille", 24, "+6", "Champions League Qualifiers"),
           ("Monaco", "Monaco", 23, "+5", "Europa League"), ("Nice", "Nice", 21, "+3", "Conference League Qualifiers"),
           ("Lyon", "Lyon", 20, "+2", "")]
    put("espn:st:fra.1", [{"rang": i + 1, "equipe": t[0], "court": t[1], "id": str(i), "pts": str(t[2]), "j": "14", "v": "", "n": "", "d": "",
                           "diff": t[3], "note": t[4], "zone": {"Champions League": "LDC", "Champions League Qualifiers": "LDC",
                                                               "Europa League": "Europa", "Conference League Qualifiers": "Conf."}.get(t[4], ""),
                           "suivi": t[1] in ("PSG", "Marseille", "Lens", "Lille", "Monaco", "Lyon")} for i, t in enumerate(tab)])
    lundi = agenda.semaine_affichee(auj)
    cours = []
    for k, (h0, h1, titre, salle) in enumerate([("09:00", "12:30", "Réseaux · TP VLAN", "B204"), ("14:00", "17:30", "Sécurité · Pare-feu", "B112"),
                                               ("14:00", "17:30", "Linux avancé", "B204"), ("09:00", "12:00", "Anglais technique", "B010"),
                                               ("14:00", "17:30", "Forensic · TP", "B112")]):
        j = lundi + timedelta(days=k)
        cours.append({"cle": f"c{k}@{j:%Y%m%d}", "titre": titre, "debut": f"{j}T{h0}", "fin": f"{j}T{h1}", "detail": f"Salle {salle}", "source": "ecole"})
    put(f"ical:v2:ecole:{lundi}:lien", cours)
    db.run("INSERT INTO notes_cours (cle, note) VALUES (?,?)", cours[1]["cle"], "Apporter la VM pfSense")
    for lib, ech, f in (("Envoyer la lettre Capgemini", "", 0), ("Rendu TP VLAN", "Jeudi", 0), ("Installer Claude Code sur le homelab", "", 1)):
        db.run("INSERT INTO taches (libelle, echeance, faite) VALUES (?,?,?)", lib, ech, f)
    lignes = [
        {"feuille": "Stages", "entreprise": "KPFSI", "poste": "Stage cybersécurité", "statut": "Refusé", "date_candidature": "2026-11-20"},
        {"feuille": "Stages", "entreprise": "CGI", "poste": "Stage SOC", "statut": "Refusé", "date_candidature": "2026-11-22"},
        {"feuille": "Stages", "entreprise": "Capgemini", "poste": "Stage GRC", "statut": "Candidaté", "date_candidature": "2026-12-01",
         "relance_1": (auj + timedelta(days=9)).isoformat()},
        {"feuille": "Stages", "entreprise": "Toyota Motor Manufacturing France", "poste": "Systèmes industriels", "statut": "Refusé",
         "date_candidature": "2026-11-28"},
        {"feuille": "Stages", "entreprise": "Listen Too", "poste": "Support IT & gestion de parc", "statut": "Candidaté",
         "date_candidature": "2026-12-04", "relance_1": (auj - timedelta(days=4)).isoformat()},
        {"feuille": "Stages", "entreprise": "Worldline", "poste": "Simulation d'incident & IA", "statut": "Candidaté",
         "date_candidature": "2026-12-03", "relance_1": (auj + timedelta(days=2)).isoformat()},
        {"feuille": "Stages", "entreprise": "Advens", "poste": "Cyber-résilience & crise", "statut": "Refusé", "date_candidature": "2026-12-03"},
    ]
    db.run("INSERT INTO excel_lecture (lu_le, lignes) VALUES (?,?)", db.now_iso(), json.dumps(lignes, ensure_ascii=False))
    st = lambda i, nom, ville, lat, lon, e10, sp: {"id": i, "lat": lat, "lon": lon, "cp": "", "ville": ville, "adresse": nom,  # noqa: E731
                                                  "prix": {"E10": {"prix": e10, "maj": f"{auj}T06:10"}, **({"SP95": {"prix": sp, "maj": f"{auj}T06:10"}} if sp else {})}}
    put("carburant:flux", [st("1", "Route de Douai", "Orchies", 50.47, 3.24, 1.729, None), st("2", "Rue de Lille", "Orchies", 50.476, 3.23, 1.745, 1.799),
                           st("3", "Av. Gambetta", "Somain", 50.36, 3.28, 1.712, None), st("4", "N455", "Pecquencourt", 50.38, 3.21, 1.769, 1.819),
                           st("5", "Quai", "Lille", 50.63, 3.06, 1.799, None)])
    put("carburant:noms", {"1": {"marque": "E.Leclerc", "nom": ""}, "2": {"marque": "Intermarché", "nom": ""},
                           "3": {"marque": "Intermarché", "nom": ""}, "4": {"marque": "TotalEnergies", "nom": ""}})
    for nom, dom, ville, st in (("Orange Cyberdefense", "Cyber", "Lille", "a_contacter"), ("Sopra Steria", "ESN", "Villeneuve-d'Ascq", "a_contacter"),
                                ("OVHcloud", "Éditeur", "Roubaix", "contactee"), ("Decathlon", "DSI", "Villeneuve-d'Ascq", "a_contacter")):
        db.run("INSERT INTO entreprises (nom, cle, domaine, ville, site, statut) VALUES (?,?,?,?,?,?)",
               nom, nom.lower(), dom, ville, "https://example.com", st)

if __name__ == "__main__":
    seed()
    print("données d'exemple prêtes")
