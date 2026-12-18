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
        if d is None:                                   # déjà effacée (réponse gardée ailleurs, ex. dans le chat)
            return None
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
    r = c.post(f"/taches/{tid}/supprimer")
    assert not db.row("SELECT 1 FROM taches WHERE id=?", tid) and "Annuler" in r.text
    c.post("/taches/annuler")
    assert db.row("SELECT 1 FROM taches WHERE libelle='Tester Ultron'")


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


def test_demarchage_liste(c):
    from ultron.pages import candidatures as cand
    r = c.get("/candidatures?vue=web")
    assert "À démarcher" in r.text and "Orange Cyberdefense" in r.text and "OVHcloud" not in r.text   # onglet « À contacter »
    assert "OVHcloud" in c.get("/candidatures/demarchage?onglet=contactee").text
    c.post("/candidatures/completer")
    attendre(int(db.reglage("demarchage:demande")))
    time.sleep(0.2)
    noms = {r["nom"]: r for r in db.rows("SELECT * FROM entreprises")}
    assert "Nouvelle Boîte" in noms and noms["Nouvelle Boîte"]["site"] == ""          # jamais de lien LinkedIn gardé
    assert "Capgemini" not in noms                                                    # déjà dans l'Excel
    assert len([n for n in noms if n == "Orange Cyberdefense"]) == 1
    c.post("/candidatures/entreprise/ajouter", data={"nom": "Ma Boîte", "domaine": "DSI"})
    assert db.row("SELECT 1 FROM entreprises WHERE cle='ma boîte'")
    assert cand.lancer_liste  # noqa

def test_entreprise_candidater_et_ignorer(c):
    eid = db.row("SELECT id FROM entreprises WHERE nom='Sopra Steria'")["id"]
    r = c.get(f"/candidatures/entreprise/{eid}")
    assert "J'ai candidaté" in r.text and "linkedin.com/search" in r.text and "Qui contacter" in r.text
    c.post(f"/candidatures/entreprise/{eid}/statut", data={"statut": "contactee"})
    assert db.row("SELECT statut FROM entreprises WHERE id=?", eid)["statut"] == "contactee"
    assert "Récap à valider" in c.get(f"/candidatures/entreprise/{eid}/recap").text
    r = c.post(f"/candidatures/entreprise/{eid}/candidater", data={"poste": "Alternance pentest", "type_": "Alternance"})
    assert "à reporter dans" in r.text and db.row("SELECT statut FROM entreprises WHERE id=?", eid)["statut"] == "candidatee"
    # Chat d'une entreprise démarchée, puis « Ignorer » : le chat part, le nom reste
    did = db.row("SELECT id FROM entreprises WHERE nom='Decathlon'")["id"]
    c.post("/candidatures/chat/decathlon", data={"message": "Qui contacter ?"})
    attendre(dernier_id())
    time.sleep(0.3)
    assert db.row("SELECT 1 FROM messages WHERE candidature='decathlon' AND role='ultron'")
    assert not db.row("SELECT 1 FROM demandes WHERE page='chat:decathlon'")       # gardé dans le chat, pas en double
    c.post(f"/candidatures/entreprise/{did}/ignorer")
    assert not db.row("SELECT 1 FROM messages WHERE candidature='decathlon'")
    e = db.row("SELECT * FROM entreprises WHERE id=?", did)
    assert e["statut"] == "ignoree" and e["ville"] == ""


def test_copie_excel_sans_relire(c):
    from ultron.pages import candidatures as cand
    cand.copie_appliquer([{"op": "ajouter", "feuille": "Alternances", "ligne": {"entreprise": "Thales", "poste": "SOC", "date": "2026-12-18",
                                                                                 "relance_1": "2026-12-25", "relance_2": "2027-01-01"}},
                          {"op": "relance", "entreprise": "capgemini", "date": "2026-12-18"}])
    lignes, _ = cand.excel()
    par = {l["entreprise"]: l for l in lignes}
    assert par["Thales"]["statut"] == "Candidaté" and par["Thales"]["relance_1"] == "2026-12-25"
    assert par["Capgemini"]["relance_1_faite"] is True and par["Capgemini"]["statut"] == "Relancé"
    assert db.row("SELECT count(*) n FROM excel_lecture")["n"] == 1                  # une seule copie
    assert "Thales" in {r["entreprise"] for r in demandes.a_relancer()}               # relances lues dans l'Excel seulement
    cand.copie_appliquer([{"op": "statut", "entreprise": "Thales", "statut": "Refusé", "date": "2026-12-18"}])
    assert cand.excel()[0][-1]["reponse"] == "Refus (18/12/2026)"
    assert "Thales" not in {r["entreprise"] for r in demandes.a_relancer()}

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


def test_question_effacee_apres_affichage(c):
    c.post("/demander", data={"question": "Combien de buts ?", "mode": "foot", "page": "football", "cible": "flottant"})
    did = dernier_id()
    attendre(did)
    assert "Réponse de test" in c.get(f"/demande/{did}").text
    assert not db.row("SELECT 1 FROM demandes WHERE id=?", did)                      # oubliée une fois affichée

def test_planning_creneau(c):
    r = c.post("/accueil/creneau", data={"cle": "ecole:x", "note": "Apporter le PC"})
    assert r.status_code == 200
    assert db.row("SELECT note FROM notes_cours WHERE cle='ecole:x'")["note"] == "Apporter le PC"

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
    assert "veille_brief" not in noms(lundi_19h)                  # 08:15 + 3 h dépassé : pas de rafale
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



def test_plus_de_relecture_automatique():
    from ultron import planificateur
    noms = [t[0] for t in planificateur._taches()]
    assert noms == ["veille_brief", "bourse_pourquoi"]

def test_modeles_et_cache_sans_attente():
    from ultron import claude
    from ultron.collectors import obtenir
    assert claude.modele_pour("accueil", "domotique") == "haiku" and claude.modele_pour("excel", "candidatures") == "haiku"
    assert claude.modele_pour("bourse:pourquoi", "bourse") == "sonnet" and claude.modele_pour("avis:1", "foot") == "sonnet"
    assert claude.modele_pour("demarchage", "candidatures") == "sonnet" and claude.modele_pour("accueil", "accueil") == "sonnet"
    assert "--model" in claude.commande(claude.MODES["accueil"], "x", "haiku")
    db.cache_put("t:swr", [1], -1)                      # déjà périmé
    appels = []
    d = obtenir("t:swr", 60, "Test", lambda: appels.append(1) or [2])
    assert d.ok and d.valeur == [1]                     # rendu tout de suite, mise à jour en fond
    time.sleep(0.3)
    assert appels and db.cache_get("t:swr")[0] == [2]


def test_cv(c):
    from ultron.pages import candidatures as cand
    r = c.post("/candidatures/cv", files={"fichier": ("cv.txt", "Léo Dupuy, cybersécurité, pfSense, OSINT".encode(), "text/plain")})
    assert r.status_code == 200 and "CV remplacé" in r.text and r.headers.get("HX-Refresh") == "true"
    assert "pfSense" in cand.cv_texte()

def test_menage(tmp_path):
    from ultron import menage
    db.run("INSERT INTO demandes (mode, question, statut, cree_le) VALUES ('accueil','vieux','fini',datetime('now','-25 hours'))")
    db.run("INSERT INTO demandes (mode, question, statut) VALUES ('accueil','recent','fini')")
    db.run("INSERT INTO messages (candidature, role, texte, cree_le) VALUES ('kpfsi','moi','x',datetime('now','-2 days'))")   # refusée
    db.run("INSERT INTO messages (candidature, role, texte, cree_le) VALUES ('capgemini','moi','x',datetime('now','-30 days'))")  # en cours
    db.run("INSERT INTO messages (candidature, role, texte) VALUES ('cgi','moi','x')")      # refusée : part tout de suite
    menage.base()
    assert not db.row("SELECT 1 FROM demandes WHERE question='vieux'") and db.row("SELECT 1 FROM demandes WHERE question='recent'")
    assert not db.row("SELECT 1 FROM messages WHERE candidature='kpfsi'") and not db.row("SELECT 1 FROM messages WHERE candidature='cgi'")
    assert db.row("SELECT 1 FROM messages WHERE candidature='capgemini'")
    p = tmp_path / "-opt-ultron-modes-foot"; p.mkdir()
    autre = tmp_path / "-home-leo-perso"; autre.mkdir()
    for f in (p / "a.jsonl", p / "b.jsonl", autre / "c.jsonl"):
        f.write_text("x")
    os.utime(p / "a.jsonl", (time.time() - 25 * 3600,) * 2)
    os.utime(autre / "c.jsonl", (time.time() - 25 * 3600,) * 2)
    assert menage.claude_code(tmp_path) == 1
    assert not (p / "a.jsonl").exists() and (p / "b.jsonl").exists() and (autre / "c.jsonl").exists()


def test_version_mobile_et_installable(c):
    tel = {"user-agent": "Mozilla/5.0 (Linux; Android 14; SM-S931B) Mobile"}
    c.get("/?vue=mobile", headers=tel)
    for url in ("/", "/candidatures", "/football", "/domotique", "/bourse", "/candidatures?sel=listen%20too"):
        r = c.get(url, headers=tel)
        assert r.status_code == 200 and 'class="nav-m"' in r.text, url
    assert 'class="nav-m"' not in c.get("/", headers={"cookie": "ultron-vue="}).text   # ordinateur : version web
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


def test_javascript_valide():
    """Une erreur de syntaxe dans ultron.js casse toute l'interface (vu le 18/12)."""
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("node absent")
    js = ICI.parent.parent / "frontend" / "static" / "ultron.js"
    assert subprocess.run(["node", "--check", str(js)], capture_output=True).returncode == 0


def test_notifications(c, monkeypatch):
    from datetime import date, datetime
    from ultron import notifs
    from ultron.collectors import Donnee
    cle = c.get("/notifs/cle").json()["cle"]
    assert len(cle) > 60 and notifs.CLE_PRIVEE.exists() and oct(notifs.CLE_PRIVEE.stat().st_mode)[-3:] == "600"
    assert c.post("/notifs/abonner", json={"endpoint": "https://push.example/x", "keys": {"p256dh": "a", "auth": "b"}}).json()["ok"]
    assert c.post("/notifs/abonner", json={"endpoint": "http://pas-https"}).status_code == 400
    envois = []
    monkeypatch.setattr(notifs, "envoyer", lambda t, x, url="/", tag="": envois.append((t, x)) or 1)
    # Créneau : premier trou d'1 h entre les cours
    cours = [{"debut": "2026-12-22T09:00", "fin": "2026-12-22T11:00"}, {"debut": "2026-12-22T11:00", "fin": "2026-12-22T12:00"}]
    a, b = notifs.creneau_libre(date(2026, 12, 22), cours)
    assert a.hour == 13 and b.hour == 14
    # Homelab : rien au premier passage, puis « arrêté », puis « de retour »
    import ultron.collectors.proxmox as px
    monkeypatch.setattr(notifs.config, "PVE_TOKEN", "x")
    etat = lambda ok: Donnee({"services": [{"id": "100", "nom": "Jellyfin", "ok": ok}]}, "Proxmox", "", True)  # noqa: E731
    db.set_reglage("notif:homelab", "")
    monkeypatch.setattr(px, "etat", lambda: etat(True)); notifs.homelab()
    monkeypatch.setattr(px, "etat", lambda: etat(False)); notifs.homelab()
    monkeypatch.setattr(px, "etat", lambda: etat(True)); notifs.homelab()
    assert [t for t, _ in envois] == ["Homelab : service arrêté", "Homelab : de retour"]
    # Relance due : une seule notification par jour
    envois.clear()
    lundi = datetime(2026, 12, 21, 9, 30, tzinfo=db.now_local().tzinfo)
    monkeypatch.setattr(demandes, "a_relancer", lambda: [{"entreprise": "Capgemini", "dans": 0, "retard": False}])
    notifs.relances_du_jour(lundi); notifs.relances_du_jour(lundi)
    assert envois == [("Relance à faire", "Capgemini")]


def test_trajets_carburant(c, monkeypatch):
    import io
    import zipfile
    from ultron.collectors import carburant
    xml = ('<?xml version="1.0" encoding="ISO-8859-1"?><pdv_liste><pdv id="59310001" latitude="5047000" longitude="324000" cp="59310">'
           '<adresse>Route de Douai</adresse><ville>ORCHIES</ville><prix nom="E10" id="5" maj="2026-12-18 06:10:00" valeur="1.729"/>'
           '<prix nom="Gazole" id="1" maj="2026-12-18 06:10:00" valeur="1.689"/></pdv></pdv_liste>').encode("iso-8859-1")
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("PrixCarburants_instantane.xml", xml)
    s = carburant.lire_flux(b.getvalue())
    assert s == [{"id": "59310001", "lat": 50.47, "lon": 3.24, "cp": "59310", "ville": "Orchies", "adresse": "Route de Douai",
                  "prix": {"E10": {"prix": 1.729, "maj": "2026-12-18T06:10"}}}]
    monkeypatch.setenv("CARBURANT_FAVORIS", "Leclerc@Orchies;Intermarché@Orchies;Intermarché@Somain;Total@Pecquencourt")
    mes = carburant.mes_stations((50.40, 3.38))
    assert [x["nom"] for x in mes] == ["Intermarché", "E.Leclerc", "Intermarché", "TotalEnergies"]   # triées par prix
    assert mes[0]["waze"] == "https://waze.com/ul?ll=50.36,3.28&navigate=yes"
    r = c.post("/trajets/stations", data={"lat": "50.62", "lon": "3.05"})
    assert "Autour de moi" in r.text and "Quai" in r.text and "waze.com" in r.text
    assert "Trajets" in c.get("/trajets").text
    c.post("/trajets/entretien", data={"cle": "vidange", "quand": "2027-03-01"})
    assert db.reglage("entretien:vidange") == "2027-03-01"


def test_trajets_transports(c, monkeypatch):
    from ultron.collectors import Donnee, transports
    monkeypatch.delenv("SNCF_KEY", raising=False)
    assert "Clé SNCF à ajouter" in c.get("/trajets/transports").text
    monkeypatch.setattr(transports, "trains", lambda de, vers, n=3: Donnee(
        [{"depart": "07:42", "arrivee": "08:05", "retard": 6, "supprime": False, "perturbe": True, "train": "K"},
         {"depart": "08:12", "arrivee": "08:35", "retard": 0, "supprime": True, "perturbe": False, "train": "K"}], "SNCF", "", True))
    monkeypatch.setattr(transports, "metro", lambda: Donnee([], "Ilévia", "", True))
    r = c.get("/trajets/transports").text
    assert "+6 min" in r and "Supprimé" in r and "Aucune perturbation" in r


def test_ajouter_entreprise_par_ultron():
    from ultron import actions
    actions.executer({"action": "entreprise_ajouter", "nom": "Thales", "domaine": "Cyber", "ville": "Lille"})
    assert db.row("SELECT statut FROM entreprises WHERE cle='thales'")["statut"] == "a_contacter"
