#!/usr/bin/env bash
# Usage: get_schedule.sh <fra.1|eng.1|esp.1|ger.1> <nom d'équipe>
# Affiche forme (5 derniers matchs), derniers résultats et prochains matchs. Source: ESPN.
set -euo pipefail
case "${1:-}" in fra.1|eng.1|esp.1|ger.1) ;; *) echo "Usage: $0 <fra.1|eng.1|esp.1|ger.1> <équipe>" >&2; exit 2;; esac
[ -n "${2:-}" ] || { echo "Usage: $0 <ligue> <équipe>" >&2; exit 2; }
league="$1"; team="$2"
st=$(curl -sf -m 20 "https://site.api.espn.com/apis/v2/sports/soccer/$league/standings")
read -r tid tname < <(printf '%s' "$st" | python3 -I -c '
import sys, json, unicodedata
norm = lambda s: "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")
q = norm(sys.argv[1]); hits = []
for e in json.load(sys.stdin)["children"][0]["standings"]["entries"]:
    n = e["team"]["displayName"]
    if q in norm(n): hits.append((e["team"]["id"], n.replace(" ", "_")))
if len(hits) != 1:
    sys.stderr.write("Équipe introuvable ou ambiguë: %s\n" % sys.argv[1]); sys.exit(3)
print(*hits[0])' "$team")
tname=${tname//_/ }
# sans paramètre: matchs joués ; avec ?fixture=true: matchs à venir
base="https://site.api.espn.com/apis/site/v2/sports/soccer/$league/teams/$tid/schedule"
{ curl -sf -m 20 "$base"; echo; curl -sf -m 20 "$base?fixture=true"; echo; } | python3 -I -c '
import sys, json, datetime
tid, tname, league = sys.argv[1:4]
ev = {}
for line in sys.stdin.read().splitlines():
    if line.strip():
        for e in json.loads(line)["events"]: ev[e["id"]] = e
ev = sorted(ev.values(), key=lambda e: e["date"])
played, nxt = [], []
for e in ev:
    c = e["competitions"][0]
    (played if c["status"]["type"]["state"] == "post" else nxt).append((e, c))
print("Source: ESPN (%s, équipe %s)" % (league, tname))
print("Récupéré le: %s" % datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
form, rows = [], []
for e, c in played[-5:]:
    me = next(x for x in c["competitors"] if x["team"]["id"] == tid)
    op = next(x for x in c["competitors"] if x["team"]["id"] != tid)
    ms, os_ = me["score"]["displayValue"], op["score"]["displayValue"]
    r = "V" if me.get("winner") else ("D" if op.get("winner") else "N")
    form.append(r)
    lieu = "domicile" if me["homeAway"] == "home" else "extérieur"
    rows.append("%s %s %s-%s vs %s (%s)" % (e["date"][:10], r, ms, os_, op["team"]["displayName"], lieu))
print("Forme (5 derniers, du plus ancien au plus récent): %s" % " ".join(form))
print("Derniers résultats:")
for r in rows: print("  " + r)
print("Prochains matchs:")
for e, c in nxt[:3]: print("  %s UTC %s" % (e["date"][:16].replace("T", " "), e["name"]))
if not nxt: print("  indisponible")
' "$tid" "$tname" "$league"
