"""Candidatures : offres proposées, suivi (Excel = source de vérité), lettre, chat, relances.

Règles : l'Excel n'est jamais supprimé ni recréé ; Ultron n'envoie aucun mail ;
toute écriture passe par un récap validé par Léo. L'écriture dans l'Excel reste
coupée (EXCEL_WRITE=0) tant que le test T3 sur une copie n'est pas validé :
Ultron donne alors la ligne à recopier.
"""
from __future__ import annotations

import json
import re
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse

from .. import actions, claude, config, db, demandes

router = APIRouter()
URL = re.compile(r"https?://\S+")


def _web():
    from .. import web
    return web


def contient_lien(q: str) -> bool:
    return bool(URL.search(q))


def cle(entreprise: str) -> str:
    return re.sub(r"\s+", " ", entreprise.strip().lower())


# --- CV ---------------------------------------------------------------------------

def cv_texte() -> str:
    f = config.CV_DIR / "cv.txt"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def cv_info() -> dict | None:
    fichiers = [f for f in config.CV_DIR.glob("cv.*") if f.suffix != ".txt"] or list(config.CV_DIR.glob("cv.txt"))
    if not fichiers:
        return None
    f = fichiers[0]
    return {"nom": f.name, "date": date.fromtimestamp(f.stat().st_mtime), "lisible": bool(cv_texte().strip())}


def _extraire_texte(chemin: Path) -> str:
    ext = chemin.suffix.lower()
    if ext in (".txt", ".md"):
        return chemin.read_text(encoding="utf-8", errors="replace")
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n".join(p.extract_text() or "" for p in PdfReader(str(chemin)).pages)
    if ext == ".docx":
        with zipfile.ZipFile(chemin) as z:
            xml = z.read("word/document.xml").decode("utf-8", errors="replace")
        return re.sub(r"<[^>]+>", " ", xml.replace("</w:p>", "\n"))
    return ""


@router.post("/candidatures/cv", response_class=HTMLResponse)
async def cv_remplacer(fichier: UploadFile = File(...)) -> HTMLResponse:
    ext = Path(fichier.filename or "").suffix.lower()
    if ext not in (".pdf", ".docx", ".txt", ".md"):
        return HTMLResponse(_web().toast("Format refusé : PDF, DOCX, TXT ou MD."))
    contenu = await fichier.read()
    if len(contenu) > 10 * 1024 * 1024:
        return HTMLResponse(_web().toast("Fichier trop lourd (10 Mo max)."))
    for ancien in config.CV_DIR.glob("cv.*"):
        ancien.unlink()                                   # un seul CV actif
    dest = config.CV_DIR / f"cv{ext}"
    dest.write_bytes(contenu)
    try:
        texte = _extraire_texte(dest)
    except Exception:  # noqa: BLE001
        texte = ""
    if ext != ".txt":
        (config.CV_DIR / "cv.txt").write_text(texte, encoding="utf-8")
    msg = "CV remplacé" + ("" if texte.strip() else " · texte illisible, Ultron ne pourra pas s'en servir")
    if texte.strip() and reevaluer():
        msg += " · offres réévaluées avec ce CV"
    resp = HTMLResponse(_web().toast(msg))
    resp.headers["HX-Refresh"] = "true"
    return resp


PROMPT_REEVAL = """Compare chaque offre au CV de Léo (étudiant en cybersécurité, Ynov B2). N'invente rien.
Réponds UNIQUEMENT par un bloc ```json : liste de
{{"id":id,"correspondance":0-100,"colle":"ce qui colle (court)","bloque":"ce qui bloque (court)","resume":"2 phrases"}}
Offres :
{offres}
CV :
{cv}"""


def a_reevaluer() -> list[dict]:
    """Offres notées sans CV (« CV absent ») alors qu'il y en a un maintenant."""
    if not cv_texte().strip():
        return []
    return db.rows("SELECT * FROM offres WHERE statut IN ('proposee','en_cours') AND "
                   "(colle LIKE '%CV absent%' OR bloque LIKE '%CV absent%' OR resume LIKE '%CV absent%')")


def reevaluer() -> int:
    """Relance la comparaison au CV (Haiku, une demande) pour les offres notées sans CV. 0 si rien à faire."""
    offres = a_reevaluer()
    if not offres:
        return 0
    ids = {o["id"] for o in offres}

    async def apres(did: int, res: claude.Resultat) -> None:
        val = claude.premier_json(res.texte)
        for t in val if isinstance(val, list) else []:
            try:
                oid = int(t.get("id"))
                corr = int(t.get("correspondance"))
            except (TypeError, ValueError, AttributeError):
                continue
            if oid in ids:
                db.run("UPDATE offres SET correspondance=?, colle=?, bloque=?, resume=?, maj_le=datetime('now') WHERE id=?",
                       corr, str(t.get("colle", ""))[:400], str(t.get("bloque", ""))[:400], str(t.get("resume", ""))[:1200], oid)
    txt = "\n".join(f"id {o['id']} · {o['titre']} · {o['entreprise']} · {o['lieu']} · {o['url']} · {(o['resume'] or '')[:400]}" for o in offres)
    return demandes.creer("candidatures", "recherche:reeval", "Réévaluer les offres avec ton CV",
                          PROMPT_REEVAL.format(offres=txt, cv=cv_texte()[:5000]), apres)


# --- Données de la page -------------------------------------------------------------

def expirer() -> None:
    limite = (db.now_local() - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")
    db.run("UPDATE offres SET statut='expiree' WHERE statut='proposee' AND maj_le < ?", limite)


def excel() -> tuple[list[dict], str]:
    r = db.row("SELECT lu_le, lignes FROM excel_lecture ORDER BY id DESC LIMIT 1")
    return (json.loads(r["lignes"]), r["lu_le"]) if r else ([], "")


def _statut_affiche(statut: str, retard: bool) -> str:
    s = (statut or "").lower()
    if "refus" in s:
        return "Refusé"
    if "entretien" in s:
        return "Entretien"
    if retard:
        return "Retard"
    return "Candidaté" if s else "?"


def mes_candidatures() -> list[dict]:
    """Excel (source de vérité) + candidatures envoyées pas encore lues dans l'Excel."""
    lignes, _ = excel()
    retards = {cle(r["entreprise"]) for r in demandes.a_relancer() if r["retard"]}
    out, vus = [], set()
    for l in lignes:
        ent = str(l.get("entreprise", "")).strip()
        if not ent:
            continue
        k = cle(ent)
        vus.add(k)
        out.append({"cle": k, "entreprise": ent, "poste": l.get("poste", ""), "lieu": l.get("lieu", ""),
                    "statut": _statut_affiche(l.get("statut", ""), k in retards), "excel": l, "offre": None})
    for o in db.rows("SELECT * FROM offres WHERE statut='candidatee' ORDER BY date_envoi DESC"):
        k = cle(o["entreprise"])
        offre_existante = next((c for c in out if c["cle"] == k), None)
        if offre_existante:
            offre_existante["offre"] = o
            continue
        out.insert(0, {"cle": k, "entreprise": o["entreprise"], "poste": o["titre"], "lieu": o["lieu"],
                       "statut": _statut_affiche(o.get("suivi") or "Candidaté", k in retards), "excel": None, "offre": o})
    for c in out:                                           # date du refus (« Refus (16/12/2026) » dans l'Excel)
        c["refus_le"] = ""
        if c["statut"] == "Refusé":
            t = str((c["excel"] or {}).get("reponse", ""))
            mo = re.search(r"(\d{2})/(\d{2})/\d{4}", t) or re.search(r"\d{4}-(\d{2})-(\d{2})", t)
            if mo:
                c["refus_le"] = f"{mo.group(1)}/{mo.group(2)}" if "/" in mo.group(0) else f"{mo.group(2)}/{mo.group(1)}"
    ordre = {"Retard": 0, "Entretien": 1, "Candidaté": 2, "?": 3, "Refusé": 4}
    out.sort(key=lambda c: ordre.get(c["statut"], 3))
    return out


def etapes(c: dict) -> list[tuple[str, str, bool]]:
    ex = c.get("excel") or {}
    o = c.get("offre") or {}
    envoi = ex.get("date_candidature") or o.get("date_envoi") or ""
    rel = {r["numero"]: r for r in db.rows("SELECT * FROM relances WHERE lower(entreprise)=?", c["cle"])}
    out = [("Envoi", _jj(envoi) or "—", bool(envoi))]
    for n in (1, 2):
        d = ex.get(f"relance_{n}") or (rel.get(n) or {}).get("date_prevue", "")
        faite = bool(ex.get(f"relance_{n}_faite") or (rel.get(n) or {}).get("faite"))
        en_retard = d and not faite and d < db.now_local().date().isoformat()
        out.append((f"Relance {n}", (_jj(d) + (" !" if en_retard else "")) if d else "—", faite))
    rep = ex.get("reponse") or ("refus" if "refus" in str(ex.get("statut", "")).lower() else "")
    out.append(("Réponse", rep or "—", bool(rep)))
    return out


def _jj(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}" if re.match(r"\d{4}-\d{2}-\d{2}", iso or "") else (iso or "")


def _ctx(sel: str = "") -> dict:
    expirer()
    offres = db.rows("SELECT * FROM offres WHERE statut IN ('proposee','en_cours') ORDER BY statut='en_cours' DESC, id DESC")
    cands = mes_candidatures()
    lignes, lu_le = excel()
    choix = None
    if sel.startswith("o"):
        choix = {"type": "offre", "o": db.row("SELECT * FROM offres WHERE id=?", int(sel[1:]))}
    elif cands:
        c = next((x for x in cands if x["cle"] == sel), None) or next((x for x in cands if x["statut"] != "Refusé"), cands[0])
        choix = {"type": "cand", "c": c}
    return {"offres": offres, "cands": cands, "lu_le": lu_le, "choix": choix, "cv": cv_info(),
            "excel_ok": bool(config.EXCEL_URI), "ecriture": config.EXCEL_WRITE}


@router.get("/candidatures", response_class=HTMLResponse)
def page(request: Request, sel: str = "") -> HTMLResponse:
    ctx = _ctx(sel)
    if ctx["choix"] and ctx["choix"]["type"] == "cand":
        ctx.update(_fiche(ctx["choix"]["c"]))
    elif ctx["choix"] and ctx["choix"]["o"]:
        did = db.reglage(f"lettre:{ctx['choix']['o']['id']}")
        ctx["dem"] = demandes.lire(int(did)) if did else None
    return _web().page(request, "candidatures.html", active="candidatures", persona="ULTRON", mode="candidatures", **ctx)


def _fiche(c: dict) -> dict:
    return {"c": c, "etapes": etapes(c), "messages": chat_messages(c["cle"]), "cv": cv_info()}


@router.get("/candidatures/offres", response_class=HTMLResponse)
def bloc_offres(request: Request) -> HTMLResponse:
    return _web().fragment(request, "partials/cand_offres.html", **_ctx())


@router.get("/candidatures/liste", response_class=HTMLResponse)
def bloc_liste(request: Request, sel: str = "") -> HTMLResponse:
    return _web().fragment(request, "partials/cand_liste.html", **_ctx(sel))


@router.get("/candidatures/fiche/{k}", response_class=HTMLResponse)
def fiche(request: Request, k: str) -> HTMLResponse:
    c = next((x for x in mes_candidatures() if x["cle"] == k), None)
    if not c:
        return HTMLResponse('<div class="sub">Candidature introuvable.</div>')
    resp = _web().fragment(request, "partials/cand_fiche.html", **_fiche(c))
    resp.headers["HX-Trigger-After-Settle"] = json.dumps({"ultron-sel": k})
    return resp


# --- Actualiser : relire l'Excel (lecture seule) ---------------------------------------

PROMPT_EXCEL = """Lis l'Excel « Suivi de Candidatures.xlsx » de Léo sur OneDrive, en LECTURE SEULE (n'écris rien).
{ou}
Lis les feuilles « Stages » et « Alternances ». Pour chaque ligne remplie, donne un objet JSON :
{{"feuille":"Stages","ligne":3,"entreprise":"...","poste":"...","lieu":"...","statut":"...","date_candidature":"AAAA-MM-JJ",
 "relance_1":"AAAA-MM-JJ","relance_1_faite":false,"relance_2":"AAAA-MM-JJ","relance_2_faite":false,"contact":"...","reponse":"...","lien":"..."}}
Mets "" quand une case est vide. Les dates au format AAAA-MM-JJ. Réponds UNIQUEMENT par un bloc ```json contenant la liste."""


def lancer_lecture_excel() -> int:
    ou = (f"Identifiant du fichier : {config.EXCEL_URI} (lis-le avec read_resource)." if config.EXCEL_URI else
          "Trouve-le en parcourant le drive depuis drive:///users/me (sharepoint_search ne le trouve pas).")

    async def apres(did: int, res: claude.Resultat) -> None:
        val = claude.premier_json(res.texte)
        lignes = val if isinstance(val, list) else [val] if isinstance(val, dict) else []
        lignes = [l for l in lignes if isinstance(l, dict) and l.get("entreprise")]
        if lignes:
            db.run("INSERT INTO excel_lecture (lu_le, lignes) VALUES (?,?)", db.now_iso(), json.dumps(lignes, ensure_ascii=False))
            db.run("DELETE FROM excel_lecture WHERE id NOT IN (SELECT id FROM excel_lecture ORDER BY id DESC LIMIT 5)")
        else:
            db.run("UPDATE demandes SET statut='erreur', reponse='Excel lu mais aucune ligne reconnue.' WHERE id=?", did)

    return demandes.creer("candidatures", "excel", "Actualiser : relire l'Excel", PROMPT_EXCEL.format(ou=ou), apres)


@router.post("/candidatures/actualiser", response_class=HTMLResponse)
async def actualiser(request: Request) -> HTMLResponse:
    did = lancer_lecture_excel()
    return _web().fragment(request, "partials/demande.html", d=demandes.lire(did), cible="flottant")


# --- Ajouter une offre par lien / chercher des offres --------------------------------

PROMPT_OFFRE = """Léo (étudiant en cybersécurité, Lille) a collé le lien d'une offre : {url}
Lis la page de l'offre (WebFetch). Compare-la à son CV ci-dessous.
Réponds UNIQUEMENT par un bloc ```json :
{{"url":"{url}","titre":"...","entreprise":"...","type":"Stage|Alternance","lieu":"...","correspondance":0-100,
 "colle":"ce qui colle avec le CV (court)","bloque":"ce qui peut bloquer (court)","resume":"3 phrases sur le poste"}}
N'invente rien : si une info manque sur la page, mets "". Si la page est illisible, mets "titre":"" .
CV de Léo :
{cv}"""


def lire_offre_depuis_lien(question: str) -> int:
    url = URL.search(question).group(0).rstrip(").,;")

    async def apres(did: int, res: claude.Resultat) -> None:
        o = claude.premier_json(res.texte)
        if isinstance(o, list):
            o = o[0] if o else None
        if isinstance(o, dict) and o.get("titre"):
            o["url"] = url
            actions.ajouter_offre(o, "manuel")
        else:
            db.run("UPDATE demandes SET statut='erreur', reponse='offre illisible : vérifie le lien.' WHERE id=?", did)

    cv = cv_texte()[:6000] or "(aucun CV enregistré : n'évalue pas la correspondance, mets null)"
    return demandes.creer("candidatures", "offre", "Lire l'offre : " + url[:80], PROMPT_OFFRE.format(url=url, cv=cv), apres)


PROMPT_RECHERCHE = """Cherche sur le web des offres RÉCENTES (moins de 15 jours) pour Léo, étudiant en cybersécurité près de Lille :
stage (juin 2027) ou alternance (septembre 2027), en cybersécurité, réseau ou systèmes, à Lille et sa métropole.
Sources publiques uniquement (sites d'entreprises, Welcome to the Jungle, HelloWork, Indeed, APEC…). JAMAIS LinkedIn.
Exclus ces entreprises déjà contactées : {deja}.
Garde au plus 5 offres dont tu as lu la page. Pour chacune, compare au CV ci-dessous.
Réponds UNIQUEMENT par un bloc ```json : liste de
{{"url":"...","titre":"...","entreprise":"...","type":"Stage|Alternance","lieu":"...","correspondance":0-100,"colle":"...","bloque":"...","resume":"..."}}
CV :
{cv}"""


PROMPT_TRI = """Voici des offres d'alternance autour de Lille (API officielle La bonne alternance, {heure}), déjà filtrées
sur les métiers informatiques. Léo est étudiant en cybersécurité (Ynov B2). Compare chaque offre à son CV.
Garde seulement celles qui ont un vrai rapport avec la cybersécurité, le réseau, les systèmes ou le support IT (au plus 8).
N'invente rien : uniquement ce qui est écrit dans l'offre et le CV.
Réponds UNIQUEMENT par un bloc ```json : liste de
{{"i":numéro,"correspondance":0-100,"colle":"ce qui colle (court)","bloque":"ce qui bloque (court)","resume":"2 phrases"}}
Offres :
{offres}
CV :
{cv}"""


def lancer_recherche() -> int:
    """Offres du jour : API La bonne alternance (sans quota), puis tri par Claude (une demande).
    Sans clé API : ancienne recherche web par Claude."""
    from ..collectors import lba
    deja = sorted({c["entreprise"] for c in mes_candidatures()} |
                  {o["entreprise"] for o in db.rows("SELECT entreprise FROM offres") if o["entreprise"]})
    if lba.configure():
        d = lba.recherche()
        connus = {r["url"] for r in db.rows("SELECT url FROM offres")}
        deja_n = {lba._norm(e) for e in deja}
        cands = [o for o in (d.valeur or []) if o["url"] not in connus and lba._norm(o["entreprise"]) not in deja_n][:25]
        if not d.ok:
            return demandes.creer_local("candidatures", "recherche", "Chercher des offres",
                                        f"La bonne alternance indisponible : {d.erreur}", erreur=True)
        if not cands:
            return demandes.creer_local("candidatures", "recherche", "Chercher des offres",
                                        f"Aucune nouvelle offre pertinente sur La bonne alternance ({d.heure}).")

        async def apres_tri(did: int, res: claude.Resultat) -> None:
            val = claude.premier_json(res.texte)
            lst = val if isinstance(val, list) else []
            n = 0
            for t in lst:
                try:
                    o = cands[int(t.get("i")) - 1]
                except (TypeError, ValueError, IndexError, AttributeError):
                    continue
                actions.ajouter_offre(dict(o, correspondance=t.get("correspondance"), colle=t.get("colle", ""),
                                           bloque=t.get("bloque", ""), resume=t.get("resume", "")), "lba")
                n += 1
            db.run("UPDATE demandes SET reponse=? WHERE id=?",
                   f"{n} offre(s) sur {len(cands)} gardée(s) (La bonne alternance, {d.heure}).", did)

        offres = "\n".join(f"{k}. {o['titre']} · {o['entreprise']} · {o['lieu']} · début {o['debut'] or '?'} · {o['description'][:500]}"
                           for k, o in enumerate(cands, 1))
        prompt = PROMPT_TRI.format(heure=d.heure, offres=offres, cv=cv_texte()[:5000] or "(CV absent)")
        return demandes.creer("candidatures", "recherche", "Trier les offres du jour", prompt, apres_tri)

    async def apres(did: int, res: claude.Resultat) -> None:
        val = claude.premier_json(res.texte)
        lst = val if isinstance(val, list) else [val] if isinstance(val, dict) else []
        n = 0
        for o in lst:
            if isinstance(o, dict) and o.get("url") and o.get("titre") and "linkedin" not in o["url"]:
                actions.ajouter_offre(o, "auto")
                n += 1
        db.run("UPDATE demandes SET reponse=? WHERE id=?", f"{n} offre(s) ajoutée(s) à « Proposées pour toi ».\n\n" + res.texte, did)

    prompt = PROMPT_RECHERCHE.format(deja=", ".join(deja) or "aucune", cv=cv_texte()[:5000] or "(CV absent)")
    return demandes.creer("candidatures", "recherche", "Chercher des offres", prompt, apres)


@router.post("/candidatures/chercher", response_class=HTMLResponse)
async def chercher(request: Request) -> HTMLResponse:
    did = lancer_recherche()
    return _web().fragment(request, "partials/demande.html", d=demandes.lire(did), cible="flottant")


# --- Cycle d'une offre --------------------------------------------------------------------

PROMPT_LETTRE = """Rédige la lettre de motivation de Léo Dupuy pour cette offre, en suivant à la lettre la partie « Écriture » de ton CLAUDE.md.
Si l'offre a une URL, lis-la d'abord (WebFetch) pour trouver les missions précises.
Pas d'adresse ni d'objet. Réponds uniquement par la lettre, sans commentaire.
Offre :
{offre}
CV de Léo :
{cv}"""


def _lancer_lettre(oid: int) -> int:
    o = db.row("SELECT * FROM offres WHERE id=?", oid)
    offre = json.dumps({k: o[k] for k in ("titre", "entreprise", "type", "lieu", "resume", "colle", "bloque", "url")}, ensure_ascii=False)

    async def apres(did: int, res: claude.Resultat) -> None:
        db.run("UPDATE offres SET lettre=?, maj_le=datetime('now') WHERE id=?", res.texte.strip(), oid)

    db.set_reglage(f"lettre:{oid}", "")
    did = demandes.creer("candidatures", f"lettre:{oid}", f"Lettre · {o['entreprise']}",
                         PROMPT_LETTRE.format(offre=offre, cv=cv_texte()[:6000] or "(CV absent : dis-le en une ligne au lieu d'écrire la lettre)"), apres)
    db.set_reglage(f"lettre:{oid}", str(did))
    return did


@router.post("/candidatures/offre/{oid}/candidater", response_class=HTMLResponse)
def candidater(request: Request, oid: int) -> HTMLResponse:
    o = db.row("SELECT * FROM offres WHERE id=?", oid)
    if not o:
        return HTMLResponse("")
    if o["statut"] == "proposee":
        db.run("UPDATE offres SET statut='en_cours', maj_le=datetime('now') WHERE id=?", oid)
    if not o["lettre"] and not _lettre_en_cours(oid):
        _lancer_lettre(oid)
    return panneau_offre(request, oid, entete_maj=True)


def _lettre_en_cours(oid: int) -> int | None:
    did = db.reglage(f"lettre:{oid}")
    if did:
        d = db.row("SELECT statut FROM demandes WHERE id=?", int(did))
        if d and d["statut"] == "en_cours":
            return int(did)
    return None


@router.get("/candidatures/offre/{oid}/apercu", response_class=HTMLResponse)
def apercu_offre(request: Request, oid: int) -> HTMLResponse:
    o = db.row("SELECT * FROM offres WHERE id=?", oid)
    if not o:
        return HTMLResponse('<div class="sub">Offre introuvable.</div>')
    return _web().fragment(request, "partials/cand_apercu.html", o=o)


@router.get("/candidatures/offre/{oid}", response_class=HTMLResponse)
def panneau_offre(request: Request, oid: int, entete_maj: bool = False) -> HTMLResponse:
    o = db.row("SELECT * FROM offres WHERE id=?", oid)
    did = db.reglage(f"lettre:{oid}")
    dem = demandes.lire(int(did)) if did else None
    resp = _web().fragment(request, "partials/cand_offre.html", o=o, dem=dem)
    if entete_maj:
        resp.headers["HX-Trigger"] = "ultron-offres"
    return resp


@router.post("/candidatures/offre/{oid}/regenerer", response_class=HTMLResponse)
def regenerer(request: Request, oid: int) -> HTMLResponse:
    db.run("UPDATE offres SET lettre='' WHERE id=?", oid)
    _lancer_lettre(oid)
    return panneau_offre(request, oid)


@router.post("/candidatures/offre/{oid}/ignorer", response_class=HTMLResponse)
def ignorer(request: Request, oid: int) -> HTMLResponse:
    o = db.row("SELECT statut FROM offres WHERE id=?", oid)
    db.set_reglage(f"avant_ignore:{oid}", o["statut"] if o else "proposee")
    db.run("UPDATE offres SET statut='ignoree', maj_le=datetime('now') WHERE id=?", oid)
    resp = HTMLResponse(_web().toast("Offre ignorée : elle ne reviendra plus", f"/candidatures/offre/{oid}/restaurer"))
    resp.headers["HX-Trigger"] = "ultron-offres"
    return resp


@router.post("/candidatures/offre/{oid}/restaurer", response_class=HTMLResponse)
def restaurer(oid: int) -> HTMLResponse:
    db.run("UPDATE offres SET statut=?, maj_le=datetime('now') WHERE id=?", db.reglage(f"avant_ignore:{oid}", "proposee"), oid)
    resp = HTMLResponse("")
    resp.headers["HX-Trigger"] = "ultron-offres"
    return resp


@router.get("/candidatures/offre/{oid}/recap", response_class=HTMLResponse)
def recap_envoi(request: Request, oid: int) -> HTMLResponse:
    o = db.row("SELECT * FROM offres WHERE id=?", oid)
    auj = db.now_local().date()
    return _web().fragment(request, "partials/cand_recap.html", o=o, auj=auj,
                           r1=auj + timedelta(days=7), r2=auj + timedelta(days=14),
                           feuille="Alternances" if "altern" in (o["type"] or "").lower() else "Stages",
                           ecriture=config.EXCEL_WRITE)


PROMPT_ECRIRE = """Mets à jour l'Excel « Suivi de Candidatures.xlsx » de Léo (OneDrive) avec des modifications qu'il a validées.
Procédure stricte, dans cet ordre :
1) read_resource avec l'URI {uri}?as=file : tu obtiens le chemin du fichier téléchargé et sa « version ».
2) Lance {script} "<chemin téléchargé>" {num}
   Le script applique lui-même les modifications et affiche un JSON.
3) Si "ok" est false : n'envoie rien, réponds « Rien écrit : <raison> ».
4) Sinon un seul sharepoint_update_file : driveId et itemId tirés de l'URI {uri} (file:///<driveId>/<itemId>),
   contentBase64 = la valeur "reference" du JSON telle quelle, expectedBytes = "octets", ifVersion = la version lue en 1.
5) Réponds en une ligne : « OK : » suivi des éléments de "fait », ou « Rien écrit : raison »."""


SCRIPT_EXCEL = config.MODES_DIR / "excel" / "tools" / "excel_maj.sh"


def ecrire_excel(ops: list[dict], libelle: str, k: str = "") -> str:
    """Lance l'écriture dans l'Excel (si activée). Renvoie le bout de toast à afficher."""
    if not (config.EXCEL_WRITE and config.EXCEL_URI):
        return " · à reporter dans l'Excel"
    from ..excel_maj import TRAVAIL
    TRAVAIL.mkdir(parents=True, exist_ok=True)
    num = time.time_ns() // 1000                                # numéro unique des fichiers de travail
    (TRAVAIL / f"{num}.json").write_text(json.dumps(ops, ensure_ascii=False), encoding="utf-8")

    async def apres(did: int, res: claude.Resultat) -> None:
        if not res.texte.strip().startswith("OK"):
            db.run("UPDATE demandes SET statut='erreur' WHERE id=?", did)
        else:
            lancer_lecture_excel()             # relit l'Excel : la page affiche tout de suite le nouvel état
        for f in (TRAVAIL / f"{num}.json", TRAVAIL / f"{num}.xlsx"):
            f.unlink(missing_ok=True)

    did = demandes.creer("excel", f"excel_ecrire:{num}", f"Excel · {libelle}",
                         PROMPT_ECRIRE.format(uri=config.EXCEL_URI, num=num, script=SCRIPT_EXCEL), apres)
    if k:
        db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "demande", str(did))
    return " · Excel en cours de mise à jour"


@router.post("/candidatures/offre/{oid}/envoye", response_class=HTMLResponse)
def envoye(request: Request, oid: int) -> HTMLResponse:
    o = db.row("SELECT * FROM offres WHERE id=?", oid)
    if not o:
        return HTMLResponse("")
    auj = db.now_local().date()
    r1, r2 = auj + timedelta(days=7), auj + timedelta(days=14)
    db.run("UPDATE offres SET statut='candidatee', date_envoi=?, maj_le=datetime('now') WHERE id=?", auj.isoformat(), oid)
    for n, d in ((1, r1), (2, r2)):
        db.run("INSERT INTO relances (entreprise, offre_id, numero, date_prevue) VALUES (?,?,?,?)", o["entreprise"], oid, n, d.isoformat())
        db.run("INSERT INTO evenements (titre, debut, detail) VALUES (?,?,?)", f"Relance {n} · {o['entreprise']}", f"{d}T10:00", "ajoutée par Ultron")
    feuille = "Alternances" if "altern" in (o["type"] or "").lower() else "Stages"
    ligne = {"entreprise": o["entreprise"], "poste": o["titre"], "date": auj.isoformat(),
             "relance_1": r1.isoformat(), "relance_2": r2.isoformat(), "lien": o["url"]}
    k = cle(o["entreprise"])
    db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "ultron",
           f"Candidature enregistrée le {auj:%d/%m}. Relances au planning : {r1:%d/%m} et {r2:%d/%m}.")
    suite = ecrire_excel([{"op": "ajouter", "feuille": feuille, "ligne": ligne}], o["entreprise"], k)
    if "reporter" in suite:
        txt = " | ".join(str(v) for v in (auj.strftime("%d/%m/%Y"), o["titre"], o["entreprise"], "Candidaté", o["url"]))
        db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "ultron",
               f"Écriture Excel désactivée. Ligne à recopier dans l'onglet « {feuille} » :\n```brouillon\n{txt}\n```")
    msg = "Candidature enregistrée" + suite
    resp = HTMLResponse(_web().toast(msg))
    resp.headers["HX-Trigger"] = json.dumps({"ultron-offres": "", "ultron-maj": ""})
    resp.headers["HX-Redirect"] = f"/candidatures?sel={k}"
    return resp


@router.get("/candidatures/offre/{oid}/lettre", response_class=HTMLResponse)
def lettre_imprimable(request: Request, oid: int) -> HTMLResponse:
    o = db.row("SELECT * FROM offres WHERE id=?", oid)
    return _web().fragment(request, "lettre_print.html", o=o, auj=db.now_local().date())


# --- Chat de candidature ---------------------------------------------------------------

def chat_messages(k: str) -> list[dict]:
    out = []
    for m in db.rows("SELECT * FROM messages WHERE candidature=? ORDER BY id", k):
        if m["role"] == "demande":
            d = demandes.lire(int(m["texte"]))
            if d:
                out.append({"role": "demande", "d": d, "id": m["id"]})
        elif m["role"] == "proposition":
            out.append({"role": "proposition", "a": json.loads(m["texte"]), "id": m["id"]})
        elif m["role"] == "ultron":
            texte, _, brouillons = demandes.decouper(m["texte"])
            out.append({"role": "ultron", "texte": texte, "brouillons": brouillons, "id": m["id"]})
        else:
            out.append({"role": m["role"], "texte": m["texte"], "id": m["id"]})
    return out


def _prompt_chat(c: dict, question: str) -> str:
    hist = db.rows("SELECT role, texte FROM messages WHERE candidature=? AND role IN ('moi','ultron','recap') ORDER BY id DESC LIMIT 16", c["cle"])
    hist.reverse()
    anciens = db.row("SELECT count(*) n FROM messages WHERE candidature=? AND role IN ('moi','ultron')", c["cle"])["n"]
    ctx = {"candidature": {"entreprise": c["entreprise"], "poste": c["poste"], "statut": c["statut"]},
           "ligne_excel": c.get("excel"), "offre": {k: (c.get("offre") or {}).get(k) for k in ("titre", "url", "resume", "lettre", "date_envoi")},
           "historique": hist, "messages_plus_anciens_non_inclus": max(0, anciens - 16)}
    return (demandes.entete("candidatures · chat " + c["entreprise"])
            + "Contexte de cette candidature :\n```json\n" + json.dumps(ctx, ensure_ascii=False, default=str)[:20000] + "\n```\n"
            + "CV de Léo :\n" + (cv_texte()[:5000] or "(absent)") + "\n\n" + demandes.ACTIONS_DOC
            + "\nSi Léo colle un mail reçu : dis ce qu'il signifie, propose une réponse en ```brouillon et l'action statut_candidature."
            + "\nRéponds court, en français.\n\nMessage de Léo : " + question)


@router.post("/candidatures/chat/{k}", response_class=HTMLResponse)
def chat_envoyer(request: Request, k: str, message: str = Form(...)) -> HTMLResponse:
    c = next((x for x in mes_candidatures() if x["cle"] == k), None)
    if not c or not message.strip():
        return HTMLResponse("")
    db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "moi", message.strip()[:8000])

    async def apres(did: int, res: claude.Resultat) -> None:
        texte, acts, _ = demandes.decouper(res.texte)
        db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "ultron", res.texte)
        for a in acts:
            db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "proposition", json.dumps(a, ensure_ascii=False))
        db.run("DELETE FROM messages WHERE candidature=? AND role='demande' AND texte=?", k, str(did))

    did = demandes.creer("candidatures", f"chat:{k}", message.strip()[:120], _prompt_chat(c, message.strip()), apres)
    db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "demande", str(did))
    return chat(request, k)


@router.get("/candidatures/chat/{k}", response_class=HTMLResponse)
def chat(request: Request, k: str) -> HTMLResponse:
    msgs = chat_messages(k)
    attente = any(m["role"] == "demande" and m["d"]["statut"] == "en_cours" for m in msgs)
    return _web().fragment(request, "partials/cand_chat.html", k=k, messages=msgs, attente=attente)


@router.post("/candidatures/proposer/{k}", response_class=HTMLResponse)
def proposer(request: Request, k: str, statut: str = Form(...)) -> HTMLResponse:
    """Boutons Entretien / Refusé : récap direct dans le chat (sans appeler Claude)."""
    c = next((x for x in mes_candidatures() if x["cle"] == k), None)
    if c:
        a = {"action": "statut_candidature", "entreprise": c["entreprise"], "statut": statut, "date": db.now_local().date().isoformat()}
        db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", k, "proposition", json.dumps(a, ensure_ascii=False))
    return chat(request, k)


@router.post("/candidatures/proposition/{mid}", response_class=HTMLResponse)
def valider_proposition(request: Request, mid: int) -> HTMLResponse:
    m = db.row("SELECT * FROM messages WHERE id=? AND role='proposition'", mid)
    if not m:
        return HTMLResponse("")
    a = json.loads(m["texte"])
    if not a.get("fait"):
        try:
            a["msg"] = actions.executer(a)
        except ValueError as e:
            a["msg"] = f"Impossible : {e}"
        a["fait"] = db.now_iso()[11:16]
        db.run("UPDATE messages SET texte=? WHERE id=?", json.dumps(a, ensure_ascii=False), mid)
        if a.get("statut") == "Refusé":
            db.run("INSERT INTO messages (candidature, role, texte) VALUES (?,?,?)", m["candidature"], "ultron",
                   "Proposition de réponse, à envoyer toi-même :\n```brouillon\nMerci pour votre retour. Pourriez-vous me dire ce qui "
                   "a manqué à ma candidature ? Cela m'aidera pour la suite.\nLéo Dupuy\n```")
    resp = chat(request, m["candidature"])
    resp.headers["HX-Trigger"] = "ultron-maj"
    return resp
