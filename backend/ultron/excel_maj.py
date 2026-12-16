"""Mise à jour de « Suivi de Candidatures.xlsx » par du code, jamais par l'IA.

On modifie le fichier téléchargé cellule par cellule (openpyxl) : mise en forme, liens,
listes déroulantes et autres lignes restent tels quels. Rien n'est supprimé.
Chaque fonction renvoie une phrase courte (« Ligne 11 ajoutée (Stages) ») ou lève ValueError.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime

import openpyxl

FEUILLES = ("Stages", "Alternances")
PREMIERE = 4                      # lignes 1 à 3 = en-têtes
COL = {"date": 1, "type": 2, "poste": 3, "entreprise": 4, "secteur": 5, "contact": 6,
       "statut": 10, "r1": 11, "r2": 12, "r3": 13, "rdv": 14, "reponse": 16}
STATUTS = ("À contacter", "Candidaté", "Relancé", "Entretien", "Refusé")


def _norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _jour(d) -> date:
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    return date.fromisoformat(str(d)[:10]) if d else date.today()


def _fr(d) -> str:
    return _jour(d).strftime("%d/%m/%Y")


def _derniere(ws) -> int:
    n = PREMIERE - 1
    for r in range(PREMIERE, ws.max_row + 1):
        if any(ws.cell(r, c).value not in (None, "") for c in (1, 3, 4)):
            n = r
    return n


def trouver(wb, entreprise: str):
    """(feuille, ligne) de l'entreprise ; la plus récente si plusieurs."""
    cible, trouve = _norm(entreprise), None
    if not cible:
        raise ValueError("entreprise vide")
    for nom in FEUILLES:
        ws = wb[nom]
        for r in range(PREMIERE, _derniere(ws) + 1):
            v = _norm(ws.cell(r, COL["entreprise"]).value)
            if v and (v == cible or v.startswith(cible + " ") or cible.startswith(v + " ")):
                trouve = (ws, r)
    if not trouve:
        raise ValueError(f"« {entreprise} » absente de l'Excel")
    return trouve


def ajouter(wb, feuille: str, l: dict) -> str:
    if feuille not in FEUILLES:
        raise ValueError(f"feuille inconnue : {feuille}")
    try:
        trouver(wb, l.get("entreprise", ""))
        raise ValueError(f"« {l.get('entreprise')} » est déjà dans l'Excel")
    except ValueError as e:
        if "déjà" in str(e):
            raise
    ws = wb[feuille]
    r = _derniere(ws) + 1
    modele = r - 1 if r - 1 >= PREMIERE else None
    if modele:                    # même style que la ligne au-dessus
        for c in range(1, 17):
            ws.cell(r, c)._style = ws.cell(modele, c)._style
    ws.cell(r, COL["date"]).value = datetime.combine(_jour(l.get("date")), datetime.min.time())
    ws.cell(r, COL["type"]).value = "Réponse à offre" if l.get("lien") else "Candidature spontanée"
    ws.cell(r, COL["poste"]).value = l.get("poste") or None
    if l.get("lien"):
        ws.cell(r, COL["poste"]).hyperlink = l["lien"]
    ws.cell(r, COL["entreprise"]).value = l.get("entreprise")
    if l.get("secteur"):
        ws.cell(r, COL["secteur"]).value = l["secteur"]
    ws.cell(r, COL["statut"]).value = "Candidaté"
    for n, k in ((1, "relance_1"), (2, "relance_2")):
        if l.get(k):
            ws.cell(r, COL[f"r{n}"]).value = f"{_fr(l[k])} (prévue) - relance"
    return f"Ligne {r} ajoutée ({feuille})"


def statut(wb, entreprise: str, nouveau: str, quand=None, detail: str = "") -> str:
    if nouveau not in STATUTS:
        raise ValueError(f"statut inconnu : {nouveau}")
    ws, r = trouver(wb, entreprise)
    ws.cell(r, COL["statut"]).value = nouveau
    if nouveau == "Refusé":
        ws.cell(r, COL["reponse"]).value = f"Refus ({_fr(quand)})"
    elif nouveau == "Entretien":
        cel = ws.cell(r, COL["rdv"])
        txt = _fr(quand) + (f" - {detail}" if detail else "")
        cel.value = f"{cel.value} | {txt}" if cel.value else txt
    return f"{ws.title} ligne {r} : statut « {nouveau} »"


def relance(wb, entreprise: str, quand=None, texte: str = "relance") -> str:
    """Remplit la 1re relance vide ou encore « (prévue) »."""
    ws, r = trouver(wb, entreprise)
    for n in (1, 2, 3):
        cel = ws.cell(r, COL[f"r{n}"])
        if cel.value in (None, "") or "(prévue)" in str(cel.value):
            cel.value = f"{_fr(quand)} - {texte}"
            if ws.cell(r, COL["statut"]).value == "Candidaté":
                ws.cell(r, COL["statut"]).value = "Relancé"
            return f"{ws.title} ligne {r} : relance {n} notée"
    raise ValueError(f"les 3 relances de « {entreprise} » sont déjà remplies")


def appliquer(src: str, dst: str, ops: list[dict]) -> list[str]:
    """Applique les opérations validées et enregistre dans un NOUVEAU fichier."""
    wb = openpyxl.load_workbook(src)
    out = []
    for o in ops:
        t = o.get("op")
        if t == "ajouter":
            out.append(ajouter(wb, o["feuille"], o["ligne"]))
        elif t == "statut":
            out.append(statut(wb, o["entreprise"], o["statut"], o.get("date"), o.get("detail", "")))
        elif t == "relance":
            out.append(relance(wb, o["entreprise"], o.get("date"), o.get("texte", "relance")))
        else:
            raise ValueError(f"opération inconnue : {t}")
    wb.save(dst)
    return out


# --- Ligne de commande (appelée par Claude via modes/excel/tools/excel_maj.sh) ------------

import os as _os
from pathlib import Path as _Path
# dans les données d'Ultron (le code dans /opt/ultron n'est pas modifiable par le service)
TRAVAIL = _Path(_os.environ.get("ULTRON_DATA") or _Path(__file__).resolve().parents[2] / "data") / "excel"


def main(argv: list[str]) -> int:
    """excel_maj.sh <fichier téléchargé> <numéro> : applique travail/<numéro>.json,
    écrit travail/<numéro>.xlsx et affiche ce qu'il faut pour l'envoyer."""
    import hashlib
    import json
    import sys
    if len(argv) != 2 or not argv[1].isdigit():
        print("Usage: excel_maj.sh <fichier.xlsx> <numero>", file=sys.stderr)
        return 2
    ops = json.loads((TRAVAIL / f"{argv[1]}.json").read_text(encoding="utf-8"))
    dst = TRAVAIL / f"{argv[1]}.xlsx"
    try:
        faits = appliquer(argv[0], str(dst), ops)
    except (ValueError, KeyError) as e:
        print(json.dumps({"ok": False, "raison": str(e)}, ensure_ascii=False))
        return 1
    brut = dst.read_bytes()
    print(json.dumps({"ok": True, "fait": faits, "fichier": str(dst), "octets": len(brut),
                      "reference": f"sha256:{hashlib.sha256(brut).hexdigest()}:{dst}"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
