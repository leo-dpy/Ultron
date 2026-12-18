#!/usr/bin/env python3
"""Faux `claude -p` pour les tests : imite la sortie stream-json de Claude Code."""
import json
import sys
import time

args = sys.argv[1:]
prompt = args[args.index("-p") + 1] if "-p" in args else ""
p = prompt.lower()


def ev(**k):
    print(json.dumps(k), flush=True)


ev(type="system", subtype="init")
time.sleep(0.2)


def outil(nom, entree):
    ev(type="assistant", message={"content": [{"type": "tool_use", "name": nom, "input": entree}]})
    time.sleep(0.2)


if "lis l'excel" in p:
    outil("mcp__claude_ai_Microsoft_365__read_resource", {"uri": "file:///x"})
    rep = '```json\n[{"feuille":"Stages","ligne":2,"entreprise":"Capgemini","poste":"Stage GRC","statut":"Candidaté","date_candidature":"2026-12-01","relance_1":"2026-12-24"}]\n```'
elif "liste de noms d'entreprises" in p:
    outil("WebSearch", {"query": "entreprises cybersécurité Lille"})
    rep = ('```json\n[{"nom":"Capgemini","domaine":"ESN","ville":"Lille","site":"https://www.capgemini.com"},'
           '{"nom":"Orange Cyberdefense","domaine":"Cyber","ville":"Lille","site":"https://x"},'
           '{"nom":"Nouvelle Boîte","domaine":"Réseau","ville":"Douai","site":"https://www.linkedin.com/company/x"}]\n```')
elif "chat" in p and "message de léo" in p:
    rep = ("Ils proposent un entretien.\n```brouillon\nBonjour, merci, je suis disponible.\n```\n"
           '```action\n[{"action":"statut_candidature","entreprise":"Capgemini","statut":"Entretien","date":"2026-12-20"}]\n```')
elif "analyse ce match" in p:
    outil("Bash", {"command": "./tools/get_schedule.sh fra.1 Lille"})
    rep = ('```json\n{"pct":{"dom":41,"nul":27,"ext":32},"confiance":"moyenne","raisons":[{"cote":"dom","texte":"Forme à domicile."},'
           '{"cote":"ext","texte":"Tirs cadrés."},{"cote":"incertain","texte":"Absences pas encore connues."}],'
           '"analyse":"## Forme\\nLille reste sur 2 nuls.\\n\\n## Stats\\n- Tirs : 12 contre 9","sources":["ESPN 21:30"]}\n```')
elif "demain" in p or "planning" in p:
    rep = ('Je te propose d\'ajouter l\'appel.\n```action\n[{"action":"tache_ajouter","libelle":"Préparer l\'appel","echeance":"Jeudi"}]\n```')
else:
    outil("WebSearch", {"query": "test"})
    rep = "Réponse de test, **courte**.\n- point 1\n- point 2\n\nSource : test · 21:30"

ev(type="assistant", message={"content": [{"type": "text", "text": rep}]})
ev(type="result", subtype="success", is_error=False, duration_ms=1234, result=rep)
