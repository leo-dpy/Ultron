# Ultron

Application personnelle auto-hébergée (homelab Proxmox) : une base de données d'API + Claude (Claude Code, `claude -p`) + le jugement de Léo.

## Les modes
| Mode | Dossier | Rôle |
|---|---|---|
| Ultron | `accueil/`, `candidatures/` | Accueil, candidatures (Excel OneDrive) |
| Vision | `foot/` | Football (données ESPN) |
| Jarvis | `domotique/` | Maison connectée (SwitchBot) |
| Friday | `bourse/` | Bourse, ETF |

Chaque dossier de module contient un `CLAUDE.md` (rôle et règles du mode) et un dossier `tools/` (petits scripts qui récupèrent les chiffres). L'app lance `claude -p` depuis le dossier du module, et le `CLAUDE.md` racine s'applique à tous.

## Structure
```
CLAUDE.md        règles communes
accueil/ candidatures/ domotique/ bourse/ foot/    un dossier par mode
config/          configuration non secrète (equipes.yaml)
app/             application web (FastAPI + HTMX + SQLite) : à venir
data/            données locales, JAMAIS dans Git (base SQLite, CV)
deploy/          déploiement automatique sur le conteneur
```

## Déploiement
Le dépôt est cloné dans le conteneur Proxmox (CT 106) dans `/opt/ultron`. Un timer systemd (`deploy/deploy.timer`) lance `deploy/deploy-site` toutes les 15 secondes : s'il y a un nouveau commit sur `main`, il fait `git reset --hard`, relance le build puis l'app. Même principe que DailyHub.

## Secrets
Aucun secret dans ce dépôt (il est public). Les clés et tokens sont saisis uniquement sur le homelab, dans `/etc/deploy/site.env` ou `.env` (ignorés par Git). L'identifiant de l'Excel est dans `.env` (`EXCEL_URI`, non versionné).
