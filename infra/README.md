# infra

Fichiers installés dans le conteneur 106 (ils ne s'exécutent pas depuis le dépôt). Tout est fait par `installer.sh` (une fois, en root).

| Fichier | Destination dans le conteneur | Rôle |
|---|---|---|
| `deploy-site` | `/usr/local/bin/deploy-site` | compare le dernier commit GitHub au commit déployé |
| `deploy.service`, `deploy.timer` | `/etc/systemd/system/` | lance `deploy-site` toutes les 15 s (utilisateur `runner`) |
| `site.env.example` | `/etc/deploy/site.env` | dossier, branche, build (venv + pip) et redémarrage |
| `ultron.service` | `/etc/systemd/system/` | l'app (utilisateur `leo`, port 8080, données dans `/var/lib/ultron`) |

`runner` a le droit de lancer `systemctl restart ultron` et rien d'autre (`/etc/sudoers.d/ultron-deploy`).
Les secrets (SwitchBot, jeton Proxmox lecture seule, lien iCal, identifiant de l'Excel) iront dans `/opt/ultron/.env`
(ignoré par Git, `chmod 640`, groupe `leo`). Sans eux, l'app affiche « indisponible ».
