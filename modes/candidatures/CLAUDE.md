# Candidatures : mode Ultron

Rôle : suivi des candidatures de Léo (lecture de l'Excel, récaps, relances à proposer).
Applique les règles communes de `../../CLAUDE.md`.

## Source de données
- Fichier « Suivi de Candidatures.xlsx » dans le OneDrive de Léo (feuilles « Stages » et « Alternances »).
- L'URI du fichier n'est PAS dans le dépôt (il est public) : elle est dans la variable `EXCEL_URI` du fichier `.env` à la racine (non versionné). L'app la fournit aussi dans le prompt.
- Pour l'ouvrir : parcours le drive depuis `drive:///users/me` jusqu'à l'URI (la recherche SharePoint ne trouve pas le fichier).
- Lecture seule. Toute écriture : uniquement après un récap validé par Léo (voir règles communes).

## Outils
- Connecteur Microsoft 365, en lecture seule : `read_resource` (et `sharepoint_search`).
- Autres outils à compléter après tests.
