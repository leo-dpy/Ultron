#!/usr/bin/env bash
# Usage: get_match_stats.sh <fra.1|eng.1|esp.1|ger.1> <équipe> [id_match]
# Tirs, tirs cadrés, possession par équipe pour le dernier match joué (ou id_match). Source: ESPN summary.
set -euo pipefail
case "${1:-}" in fra.1|eng.1|esp.1|ger.1) ;; *) echo "Usage: $0 <ligue> <équipe> [id_match]" >&2; exit 2;; esac
[ -n "${2:-}" ] || { echo "Usage: $0 <ligue> <équipe> [id_match]" >&2; exit 2; }
league="$1"; team="$2"; eid="${3:-}"
api="https://site.api.espn.com/apis"
if [ -z "$eid" ]; then
  st=$(curl -sf -m 20 "$api/v2/sports/soccer/$league/standings")
  tid=$(printf '%s' "$st" | python3 -I -c '
import sys, json, unicodedata
norm = lambda s: "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")
q = norm(sys.argv[1])
h = [e["team"]["id"] for e in json.load(sys.stdin)["children"][0]["standings"]["entries"] if q in norm(e["team"]["displayName"])]
if len(h) != 1:
    sys.stderr.write("Équipe introuvable ou ambiguë: %s\n" % sys.argv[1]); sys.exit(3)
print(h[0])' "$team")
  eid=$(curl -sf -m 20 "$api/site/v2/sports/soccer/$league/teams/$tid/schedule" | python3 -I -c '
import sys, json
ev = [e for e in json.load(sys.stdin)["events"] if e["competitions"][0]["status"]["type"]["state"] == "post"]
if not ev:
    sys.stderr.write("Aucun match joué\n"); sys.exit(4)
print(max(ev, key=lambda e: e["date"])["id"])')
fi
curl -sf -m 30 "$api/site/v2/sports/soccer/$league/summary?event=$eid" | python3 -I -c '
import sys, json, datetime
d = json.load(sys.stdin)
comp = d["header"]["competitions"][0]
print("Source: ESPN (%s, match %s)" % (sys.argv[1], sys.argv[2]))
print("Récupéré le: %s" % datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
print("Match du %s : %s" % (comp["date"][:10], " ".join("%s %s" % (c["team"]["displayName"], c.get("score", "?")) if i == 0 else "- %s %s" % (c.get("score", "?"), c["team"]["displayName"]) for i, c in enumerate(comp["competitors"]))))
print("Équipe | Tirs | Tirs cadrés | Possession")
for t in d["boxscore"]["teams"]:
    s = {x["name"]: x["displayValue"] for x in t.get("statistics", [])}
    poss = (s["possessionPct"] + " %") if "possessionPct" in s else "indisponible"
    print("%s | %s | %s | %s" % (t["team"]["displayName"], s.get("totalShots", "indisponible"), s.get("shotsOnTarget", "indisponible"), poss))
' "$league" "$eid"
