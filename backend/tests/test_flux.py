"""Tests de bout en bout avec un faux `claude -p` (aucun appel réseau ni quota)."""
import os
import sys
import tempfile
import time
from pathlib import Path

ICI = Path(__file__).parent
os.environ["ULTRON_DATA"] = tempfile.mkdtemp(prefix="ultron-t-")
os.environ["ULTRON_CLAUDE_BIN"] = str(ICI / "fake_claude.py")
os.environ["ULTRON_AUTO"] = "0"
os.environ.setdefault("ICAL_ECOLE_URL", "")
sys.path.insert(0, str(ICI.parent))
sys.path.insert(0, str(ICI))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import demo  # noqa: E402
from ultron import db, demandes, web  # noqa: E402

os.chmod(ICI / "fake_claude.py", 0o755)


@pytest.fixture(scope="module")
def c():
    with TestClient(web.app) as client:
        demo.seed()
        yield client


def attendre(did, n=60):
    for _ in range(n):
        d = demandes.lire(did)
        if d["statut"] != "en_cours":
            return d
        time.sleep(0.1)
    raise AssertionError("demande bloquée")


def dernier_id():
    return db.row("SELECT max(id) m FROM demandes")["m"]


def test_pages(c):
    for p in ("/", "/candidatures", "/football", "/domotique", "/bourse"):
        r = c.get(p)
        assert r.status_code == 200, p
    assert "Bonsoir" in c.get("/").text or "Bonjour" in c.get("/").text


def test_taches(c):
    r = c.post("/taches", data={"libelle": "Tester Ultron"})
    assert "Tester Ultron" in r.text
    tid = db.row("SELECT id FROM taches WHERE libelle='Tester Ultron'")["id"]
    c.post(f"/taches/{tid}/basculer")
    assert db.row("SELECT faite FROM taches WHERE id=?", tid)["faite"] == 1


def test_demander_et_valider_action(c):
    r = c.post("/demander", data={"question": "Qu'est-ce que j'ai demain ?", "mode": "auto", "page": "accueil", "cible": "centre"})
    assert r.status_code == 200 and "ULTRON" in r.text
    d = attendre(dernier_id())
    assert d["statut"] == "fini" and d["actions"][0]["action"] == "tache_ajouter"
    r = c.post(f"/actions/{d['id']}/0")
    assert "Tâche ajoutée" in r.text
    assert db.row("SELECT 1 FROM taches WHERE libelle=?", "Préparer l'appel")
    # Une 2e validation ne refait rien
    c.post(f"/actions/{d['id']}/0")
    assert db.row("SELECT count(*) n FROM taches WHERE libelle=?", "Préparer l'appel")["n"] == 1


def test_routage():
    assert demandes.router("Analyse Lille Marseille") == "foot"
    assert demandes.router("pourquoi mon ETF a baissé") == "bourse"
    assert demandes.router("allume la LED en bleu") == "domotique"
    assert demandes.router("rédige ma relance Listen Too") == "candidatures"
    assert demandes.router("salut") == "accueil"


def test_actualiser_excel(c):
    c.post("/candidatures/actualiser")
    d = attendre(dernier_id())
    assert d["statut"] == "fini", d["reponse"]
    time.sleep(0.2)
    lignes, _ = __import__("ultron.pages.candidatures", fromlist=["x"]).excel()
    assert lignes[0]["entreprise"] == "Capgemini"


def test_offre_par_lien(c):
    c.post("/demander", data={"question": "https://exemple.fr/offre", "mode": "candidatures", "page": "candidatures", "cible": "flottant"})
    attendre(dernier_id())
    time.sleep(0.2)
    o = db.row("SELECT * FROM offres WHERE url='https://exemple.fr/offre'")
    assert o and o["titre"] == "Stage SOC" and o["source"] == "manuel"


def test_candidater_lettre_envoye(c):
    oid = db.row("SELECT id FROM offres WHERE url='https://exemple.fr/offre'")["id"]
    r = c.post(f"/candidatures/offre/{oid}/candidater")
    assert r.status_code == 200
    attendre(dernier_id())
    time.sleep(0.2)
    o = db.row("SELECT * FROM offres WHERE id=?", oid)
    assert o["statut"] == "en_cours" and "Léo Dupuy" in o["lettre"]
    assert "J'ai envoyé" in c.get(f"/candidatures/offre/{oid}").text
    assert "Récap à valider" in c.get(f"/candidatures/offre/{oid}/recap").text
    r = c.post(f"/candidatures/offre/{oid}/envoye")
    assert "à reporter dans" in r.text
    assert db.row("SELECT statut FROM offres WHERE id=?", oid)["statut"] == "candidatee"
    assert db.row("SELECT count(*) n FROM relances WHERE offre_id=?", oid)["n"] == 2


def test_chat_et_proposition(c):
    r = c.post("/candidatures/chat/capgemini", data={"message": "Bonjour, nous vous proposons un entretien."})
    assert r.status_code == 200
    attendre(dernier_id())
    time.sleep(0.3)
    html = c.get("/candidatures/chat/capgemini").text
    assert "Récap à valider" in html and "Bonjour, merci" in html
    mid = db.row("SELECT id FROM messages WHERE candidature='capgemini' AND role='proposition'")["id"]
    r = c.post(f"/candidatures/proposition/{mid}")
    assert "Validé" in r.text


def test_ignorer_restaurer(c):
    oid = db.row("SELECT id FROM offres WHERE statut='proposee'")["id"]
    c.post(f"/candidatures/offre/{oid}/ignorer")
    assert db.row("SELECT statut FROM offres WHERE id=?", oid)["statut"] == "ignoree"
    c.post(f"/candidatures/offre/{oid}/restaurer")
    assert db.row("SELECT statut FROM offres WHERE id=?", oid)["statut"] == "proposee"


def test_planning_creneau(c):
    ev = db.row("SELECT id, debut FROM evenements WHERE titre='Appel Capgemini'")
    r = c.get("/accueil/creneau", params={"cle": f"perso:{ev['id']}"})
    assert "Enregistrer" in r.text
    r = c.post("/accueil/creneau", data={"cle": f"perso:{ev['id']}", "note": "OK", "jour": ev["debut"][:10], "heure": "20:30"})
    assert "déplacé" in r.text
    assert db.row("SELECT debut FROM evenements WHERE id=?", ev["id"])["debut"].endswith("20:30")


def test_securite_cle_api(monkeypatch):
    """ANTHROPIC_API_KEY ne doit jamais être transmise à claude -p."""
    import asyncio
    from ultron import claude
    vu = {}

    async def faux(*cmd, **kw):
        vu["env"] = kw["env"]
        raise FileNotFoundError

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", faux)
    asyncio.run(claude.lancer("accueil", "x"))
    assert "ANTHROPIC_API_KEY" not in vu["env"]


def test_football_avis_et_vision(c):
    r = c.post("/football/analyser/fra.1/401")
    assert "VISION ANALYSE" in r.text
    attendre(dernier_id())
    time.sleep(0.2)
    a = db.row("SELECT contenu, expire_le FROM avis WHERE match_id='401'")
    assert a and '"dom": 41' in a["contenu"]
    page = c.get("/football?comp=fra.1&match=401&ligue=fra.1").text
    assert "Confiance moyenne" in page and "41 %" in page
    c.post("/football/vision/fra.1/401", data={"question": "Qui est absent ?"})
    attendre(dernier_id())
    assert "Réponse de test" in c.get("/football/vision/fra.1/401").text


def test_domotique_sans_switchbot(c):
    r = c.post("/domotique/clim/on")
    assert "Indisponible" in r.text and "non configuré" in r.text
    assert "non configuré" in c.get("/api/domotique").text
    assert c.post("/api/domotique/led/exploser").status_code == 400


def test_bourse_api_et_page(c):
    t = c.get("/api/bourse/etf?periode=1M").text
    assert "Yahoo Finance" in t and "DCAM.PA" in t
    assert "Composition" in c.get("/bourse").text


def test_rendu_echappe():
    from ultron import rendu
    h = str(rendu.md("<script>alert(1)</script> **gras** [lien](https://a.fr)"))
    assert "<script>" not in h and "<b>gras</b>" in h and 'href="https://a.fr"' in h


def test_planificateur():
    from datetime import datetime
    from ultron import planificateur
    tz = db.now_local().tzinfo
    noms = lambda n: [x[0] for x in planificateur.a_lancer(n)]  # noqa: E731
    lundi_19h = datetime(2026, 12, 14, 19, 0, tzinfo=tz)
    assert "bourse_pourquoi" in noms(lundi_19h)
    assert "recherche_offres" not in noms(lundi_19h)              # 08:00 + 3 h dépassé : pas de rafale
    assert "bourse_pourquoi" not in noms(datetime(2026, 12, 19, 19, 0, tzinfo=tz))   # samedi
    did = db.run("INSERT INTO demandes (mode, question, statut, fini_le) VALUES ('bourse','x','fini',?)", "2026-12-14T18:01:00")
    db.set_reglage("auto:bourse_pourquoi", f"2026-12-14|{did}|1")
    assert "bourse_pourquoi" not in noms(lundi_19h)
    db.run("UPDATE demandes SET statut='erreur' WHERE id=?", did)
    assert "bourse_pourquoi" in noms(datetime(2026, 12, 14, 19, 5, tzinfo=tz))   # échec il y a plus d'1 h : on réessaie
    assert "bourse_pourquoi" not in noms(datetime(2026, 12, 14, 18, 30, tzinfo=tz))


def test_fusion_creneaux():
    from ultron.collectors import agenda
    cr = [{"cle": f"k{i}", "titre": "OSINT", "source": "ecole", "debut": f"2026-12-18T{a}", "fin": f"2026-12-18T{b}",
           "salle": s, "memo": "", "note": ""}
          for i, (a, b, s) in enumerate([("09:00", "11:00", "A12"), ("11:00", "13:00", "A12"), ("14:00", "16:00", "B3"),
                                         ("16:00", "18:00", "B3")])]
    cr.append({"cle": "x", "titre": "Soft Skills", "source": "ecole", "debut": "2026-12-18T18:00", "fin": "2026-12-18T19:00",
               "salle": "", "memo": "", "note": ""})
    out = agenda.fusionner(cr)
    assert len(out) == 2 and out[0]["debut"].endswith("09:00") and out[0]["fin"].endswith("18:00")
    assert out[0]["salle"] == "A12 · B3" and out[0]["cles"] == ["k0", "k1", "k2", "k3"]



def test_offres_lba(c, monkeypatch):
    from ultron.collectors import Donnee, lba
    from ultron.pages import candidatures as cand
    j = {"identifier": {"id": "x1"}, "apply": {"url": "https://lba.example/x1"}, "offer": {"title": "Alternance Analyste SOC",
         "description": "<p>SOC N1</p>", "publication": {"creation": "2026-12-10T00:00:00Z"}},
         "workplace": {"name": "CyberNord", "location": {"address": "Lille"}}, "contract": {"start": "2027-09-01"}}
    o = lba._offre(j)
    assert o["entreprise"] == "CyberNord" and lba.pertinente(o) and o["description"] == "SOC N1"
    assert not lba.pertinente(dict(o, titre="Alternance commercial terrain"))
    monkeypatch.setenv("OFFRES_API_KEY", "k")
    monkeypatch.setattr(lba, "recherche", lambda: Donnee([o], "La bonne alternance", "2026-12-15T23:40", True))
    did = cand.lancer_recherche()
    d = attendre(did)
    assert d["statut"] == "fini"
    monkeypatch.setattr(lba, "recherche", lambda: Donnee([], "La bonne alternance", "2026-12-15T23:40", True))
    did = cand.lancer_recherche()
    assert "Aucune nouvelle offre" in demandes.lire(did)["reponse"]


def test_modeles_et_cache_sans_attente():
    from ultron import claude
    from ultron.collectors import obtenir
    assert claude.modele_pour("accueil", "domotique") == "haiku" and claude.modele_pour("excel", "candidatures") == "haiku"
    assert claude.modele_pour("bourse:actus", "bourse") == "sonnet" and claude.modele_pour("avis:1", "foot") == "sonnet"
    assert claude.modele_pour("recherche", "candidatures") == "sonnet" and claude.modele_pour("accueil", "accueil") == "sonnet"
    assert "--model" in claude.commande(claude.MODES["accueil"], "x", "haiku")
    db.cache_put("t:swr", [1], -1)                      # déjà périmé
    appels = []
    d = obtenir("t:swr", 60, "Test", lambda: appels.append(1) or [2])
    assert d.ok and d.valeur == [1]                     # rendu tout de suite, mise à jour en fond
    time.sleep(0.3)
    assert appels and db.cache_get("t:swr")[0] == [2]


def test_cv_et_reevaluation(c):
    from ultron import actions
    from ultron.pages import candidatures as cand
    oid = actions.ajouter_offre({"url": "https://ex.org/o9", "titre": "Stage SOC", "entreprise": "Thales",
                                 "colle": "indisponible : CV absent, comparaison impossible"}, "auto")
    r = c.post("/candidatures/cv", files={"fichier": ("cv.txt", "Léo Dupuy, cybersécurité, pfSense, OSINT".encode(), "text/plain")})
    assert r.status_code == 200 and "CV remplacé" in r.text and r.headers.get("HX-Refresh") == "true"
    assert "pfSense" in cand.cv_texte()
    time.sleep(1.5)
    assert db.row("SELECT * FROM demandes WHERE page='recherche:reeval'")
    r = c.get("/candidatures/offre/%d/apercu" % oid)
    assert "Candidater" in r.text and "Ignorer" in r.text


def test_menage(tmp_path):
    from ultron import menage
    db.run("INSERT INTO demandes (mode, question, statut, cree_le) VALUES ('accueil','vieux','fini',datetime('now','-8 days'))")
    db.run("INSERT INTO demandes (mode, question, statut) VALUES ('accueil','recent','fini')")
    db.run("INSERT INTO messages (candidature, role, texte, cree_le) VALUES ('vieille','moi','x',datetime('now','-9 days'))")
    db.run("INSERT INTO messages (candidature, role, texte) VALUES ('active','moi','x')")
    menage.base()
    assert not db.row("SELECT 1 FROM demandes WHERE question='vieux'") and db.row("SELECT 1 FROM demandes WHERE question='recent'")
    assert not db.row("SELECT 1 FROM messages WHERE candidature='vieille'") and db.row("SELECT 1 FROM messages WHERE candidature='active'")
    p = tmp_path / "-opt-ultron-modes-foot"; p.mkdir()
    autre = tmp_path / "-home-leo-perso"; autre.mkdir()
    for f in (p / "a.jsonl", p / "b.jsonl", autre / "c.jsonl"):
        f.write_text("x")
    os.utime(p / "a.jsonl", (time.time() - 8 * 86400,) * 2)
    os.utime(autre / "c.jsonl", (time.time() - 8 * 86400,) * 2)
    assert menage.claude_code(tmp_path) == 1
    assert not (p / "a.jsonl").exists() and (p / "b.jsonl").exists() and (autre / "c.jsonl").exists()


def test_version_mobile_et_installable(c):
    tel = {"user-agent": "Mozilla/5.0 (Linux; Android 14; SM-S931B) Mobile"}
    for url in ("/", "/candidatures", "/football", "/domotique", "/bourse", "/candidatures?sel=listen%20too"):
        r = c.get(url, headers=tel)
        assert r.status_code == 200 and 'class="nav-m"' in r.text, url
    assert 'class="nav-m"' not in c.get("/").text                     # ordinateur : version web
    assert 'class="nav-m"' not in c.get("/?vue=web", headers=tel).text  # forcer la version web
    m = c.get("/manifest.webmanifest").json()
    assert m["display"] == "standalone" and {"192x192", "512x512"} <= {i["sizes"] for i in m["icons"]}
    assert c.get("/sw.js").status_code == 200
    assert 'crossorigin="use-credentials"' in c.get("/").text


def test_veille_cyber(c):
    from ultron import demandes
    assert demandes.router("La CVE Fortinet est-elle exploitée ?") == "veille"
    assert demandes.router("une nouvelle faille dans Windows ?") == "veille"
    tel = {"user-agent": "Mozilla/5.0 (Linux; Android 14) Mobile"}
    for h in ({}, tel):
        r = c.get("/veille", headers={**h, "cookie": "ultron-vue="})
        assert r.status_code == 200 and "Brief du jour" in r.text and "/veille" in r.text
    assert "Veille" in c.get("/").text                                 # onglet dans le dock


def test_football_autres_competitions_et_recherche(c):
    auj, psg = db.now_local().date(), demo.eq("Paris Saint-Germain", "PSG", "PSG", "#3A6FD8", eid="160")
    mam = demo.eq("Mamelodi Sundowns", "Sundowns", "MAM", "#F5C400", dom=False, eid="9001")
    db.cache_put(f"espn:sb:all:{auj:%Y%m%d}", [demo.match("901", "", auj, "23:59", psg, mam),       # un test précédent vide le cache
        demo.match("902", "", auj, "23:59", demo.eq("Real Betis", "Betis", "BET", "#00954C"), mam, suivi=False)], demo.AN)
    db.cache_put("espn:st:fra.1", [{"rang": 1, "equipe": "Paris Saint-Germain", "court": "PSG", "id": "160", "pts": "", "j": "",
                                    "v": "", "n": "", "d": "", "diff": "", "note": "", "zone": "", "suivi": True}], demo.AN)
    db.cache_put("espn:lg:901", {"slug": "fifa.intercontinental_cup", "nom": "Intercontinental Cup"}, demo.AN)
    db.cache_put("espn:lg:902", {"slug": "esp.copa_del_rey", "nom": "Copa del Rey"}, demo.AN)
    page = c.get("/football?vue=web").text
    assert "Intercontinental Cup" in page and "Betis" not in page          # mon équipe en coupe : oui ; le reste : non
    r = c.post("/football/autre", data={"texte": "Betis"})
    url = r.headers.get("HX-Redirect", "")
    assert "match=902" in url and "tous=1" not in url and "comp=" not in url
    page = c.get(url).text
    assert "Betis" in page and "Intercontinental Cup" in page   # le match cherché est ajouté, filtre « mes équipes » gardé
