# infra

Fichiers installés une seule fois dans le conteneur 106 (ils ne s'exécutent pas depuis le dépôt) :

| Fichier | Destination dans le conteneur |
|---|---|
| `deploy-site` | `/usr/local/bin/deploy-site` (chmod +x) |
| `deploy.service`, `deploy.timer` | `/etc/systemd/system/` |
| `site.env.example` | `/etc/deploy/site.env` (sans secret) |

Puis : `systemctl daemon-reload && systemctl enable --now deploy.timer`. L'utilisateur `runner` possède `/opt/ultron`.
