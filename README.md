# Ultron

Application personnelle auto-hébergée (homelab Proxmox) : une base de données d'API + Claude (Claude Code, `claude -p`) + le jugement de Léo.

## Les modes
| Mode | Dossier | Rôle |
|---|---|---|
| Ultron | `modes/accueil/`, `modes/candidatures/` | Accueil, candidatures (Excel OneDrive) |
| Vision | `modes/foot/` | Football (données ESPN) |
| Jarvis | `modes/domotique/` | Maison connectée (SwitchBot) |
| Friday | `modes/bourse/` | Bourse, ETF |

Chaque dossier de module contient un `CLAUDE.md` (rôle et règles du mode) et un dossier `tools/` (petits scripts qui récupèrent les chiffres). L'app lance `claude -p` depuis le dossier du module (dans `modes/`), et le `CLAUDE.md` racine s'applique à tous.

## Structure
```
CLAUDE.md          règles communes
backend/           FastAPI + SQLite (code Python, schéma) : à venir
frontend/          pages HTMX (templates, CSS, JS) : à venir
modes/             un dossier par mode, avec son CLAUDE.md et ses outils (tools/)
  accueil/  candidatures/  foot/  domotique/  bourse/
config/            configuration non secrète (equipes.yaml)
data/              données locales, JAMAIS dans Git (base SQLite, CV)
infra/             timer et script de déploiement du conteneur
```

## Déploiement
Les fichiers de `infra/` sont installés une fois dans le conteneur (`/etc/deploy`, `/usr/local/bin`, `/etc/systemd/system`) ; le dépôt sert à les retrouver si le conteneur est perdu. Le dépôt est cloné dans le conteneur Proxmox (CT 106) dans `/opt/ultron`. Un timer systemd (`infra/deploy.timer`) lance `infra/deploy-site` toutes les 15 secondes : s'il y a un nouveau commit sur `main`, il fait `git reset --hard`, relance le build puis l'app. Même principe que DailyHub.

## Secrets
Aucun secret dans ce dépôt (il est public). Les clés et tokens sont saisis uniquement sur le homelab, dans `/etc/deploy/site.env` ou `.env` (ignorés par Git). L'identifiant de l'Excel est dans `.env` (`EXCEL_URI`, non versionné).
