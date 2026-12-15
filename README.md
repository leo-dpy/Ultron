# Ultron

Application personnelle auto-hébergée (homelab Proxmox) : une base de données d'API + Claude (Claude Code, `claude -p`, abonnement Pro) + le jugement de Léo. Ultron propose, Léo valide.

## Les modes
| Mode | Dossier | Rôle |
|---|---|---|
| Ultron | `modes/accueil/`, `modes/candidatures/` | Accueil, candidatures (Excel OneDrive) |
| Vision | `modes/foot/` | Football (données ESPN) |
| Jarvis | `modes/domotique/` | Maison connectée (SwitchBot) |
| Friday | `modes/bourse/` | ETF Amundi PEA Monde |

Chaque mode a un `CLAUDE.md` (rôle et règles) et un dossier `tools/` (scripts qui donnent les chiffres). L'app lance `claude -p` depuis le dossier du mode ; le `CLAUDE.md` racine s'applique à tous.

## Structure
```
CLAUDE.md          règles communes
backend/           FastAPI + SQLite (ultron/), tests (tests/)
  ultron/collectors/   ESPN, Open-Meteo, Yahoo Finance, Proxmox, SwitchBot, iCal (chiffres sans IA, avec source et heure)
  ultron/pages/        une page = un fichier (accueil, candidatures, football, domotique, bourse)
  ultron/claude.py     lance claude -p (sans ANTHROPIC_API_KEY) et suit ses étapes
frontend/          gabarits HTMX (templates/), style et icônes (static/)
modes/             un dossier par mode, avec son CLAUDE.md et ses outils
config/            equipes.yaml (équipes et compétitions suivies)
data/              base SQLite en local, JAMAIS dans Git (dans le conteneur : /var/lib/ultron)
infra/             installation et déploiement automatique du conteneur
```

## Principes
- Les chiffres viennent des API (source + heure affichées) ; Claude lit, explique, rédige. Donnée absente : « indisponible ».
- Toute modification proposée par Claude s'affiche en « Récap à valider » : rien ne change sans clic.
- Ultron n'envoie aucun mail ni message. L'Excel n'est jamais supprimé ni recréé ; l'écriture reste coupée (`EXCEL_WRITE=0`) tant que le test sur une copie n'est pas validé.
- Pas de LinkedIn, pas de Proton Drive, aucun secret dans le dépôt (il est public).

## Lancer en local
```
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn ultron.web:app --reload --port 8080
.venv/bin/pip install pytest && .venv/bin/python -m pytest -q tests   # tests avec un faux claude
```

## Déploiement
Dépôt cloné dans le conteneur Proxmox 106 (`/opt/ultron`). Toutes les 15 s, un timer vérifie GitHub : à chaque nouveau commit sur `main`, il met le code à jour, installe les dépendances et redémarre l'app (port 8080). Même principe que DailyHub. Détails : `infra/README.md`.

## Secrets
Dans `/opt/ultron/.env` sur le conteneur uniquement (modèle : `.env.example`).
