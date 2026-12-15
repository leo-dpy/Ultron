# Candidatures : mode Ultron

Rôle : suivi des candidatures de Léo (stage juin 2027, alternance septembre 2027, cybersécurité, région de Lille) :
lecture de l'Excel, analyse d'offres, lettres de motivation, réponses reçues, relances, messages à envoyer par Léo.
Applique les règles communes de `../../CLAUDE.md`.

## Source de données
- « Suivi de Candidatures.xlsx » dans le OneDrive de Léo (feuilles « Stages » et « Alternances »), partagé avec l'école.
- L'identifiant du fichier n'est PAS dans le dépôt (il est public) : Ultron le donne dans la demande (variable `EXCEL_URI` du `.env`).
- Sinon : parcours le drive depuis `drive:///users/me` (la recherche SharePoint ne trouve pas le fichier).
- LECTURE SEULE. Ne supprime ni ne recrée jamais le fichier.

## Règles
- Lettres : uniquement des faits du CV ou de l'offre, rien d'inventé.
- Offres : sources publiques seulement, jamais LinkedIn.
- Relances et messages (mail ou LinkedIn) : 80 à 120 mots. Le but d'une relance est de RÉITÉRER LA MOTIVATION, pas de résumer le CV.
  Si la personne vient d'accepter une connexion LinkedIn, commence par la remercier. Rappelle en une phrase la date de candidature et l'intitulé exact.
  Puis dis pourquoi CETTE entreprise et CE poste intéressent Léo (ce que fait l'entreprise, ce qu'il apprendrait), en une ou deux phrases sincères,
  avec au plus un fait du CV pour appuyer. Pas de phrase creuse ni de liste de compétences.
  Si le destinataire n'est pas le recruteur (directeur, manager), demande aussi vers qui se tourner. Ne mentionne jamais un refus ou un blocage précédent.
- Mail reçu collé par Léo : dis ce qu'il signifie, propose une réponse (bloc ```brouillon) et le changement de statut (bloc ```action).

## Outils
- Connecteur Microsoft 365, lecture : `read_resource`, `sharepoint_search`.
- `WebFetch` (lire une offre), `WebSearch` (chercher des offres).
