"""Bourse : cours de l'ETF via Yahoo Finance (non officiel, sans clé)."""
from __future__ import annotations

from datetime import datetime

from .. import config
from . import Donnee, get_json, obtenir

PERIODES = {"1J": ("1d", "5m"), "1S": ("5d", "30m"), "1M": ("1mo", "1d"),
            "6M": ("6mo", "1d"), "1A": ("1y", "1wk")}


def cours(periode: str = "1J", symbole: str | None = None) -> Donnee:
    sym = symbole or config.ETF_SYMBOL
    rng, itv = PERIODES.get(periode, PERIODES["1J"])
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval={itv}"

    def charger() -> dict:
        r = get_json(url)["chart"]["result"][0]
        meta = r["meta"]
        q = r["indicators"]["quote"][0]
        pts = [(t, c) for t, c in zip(r.get("timestamp", []), q.get("close", [])) if c is not None]
        prix = meta.get("regularMarketPrice") or (pts[-1][1] if pts else None)
        veille = meta.get("chartPreviousClose") if periode == "1J" else (pts[0][1] if pts else None)
        if periode == "1J":
            veille = meta.get("previousClose") or meta.get("chartPreviousClose")
        var = (prix / veille - 1) * 100 if prix and veille else None
        return {
            "symbole": sym, "nom": meta.get("longName") or meta.get("shortName") or config.ETF_NOM,
            "devise": meta.get("currency", "EUR"), "prix": prix, "variation": var,
            "maj": datetime.fromtimestamp(meta.get("regularMarketTime", 0), config.TZ).strftime("%d/%m %H:%M"),
            "points": [[datetime.fromtimestamp(t, config.TZ).strftime("%d/%m %H:%M"), round(c, 4)] for t, c in pts],
        }
    ttl = 300 if periode in ("1J", "1S") else 3600
    return obtenir(f"yahoo:{sym}:{periode}", ttl, "Yahoo Finance", charger)


def actus(symbole: str | None = None) -> Donnee:
    """Titres liés (recherche Yahoo). Le tri par impact est fait par Friday."""
    sym = symbole or config.ETF_SYMBOL
    url = f"https://query1.finance.yahoo.com/v1/finance/search?q={sym}&newsCount=10&quotesCount=0"

    def charger() -> list[dict]:
        return [{"titre": n.get("title", ""), "lien": n.get("link", ""), "source": n.get("publisher", ""),
                 "date": datetime.fromtimestamp(n.get("providerPublishTime", 0), config.TZ).strftime("%d/%m %H:%M")}
                for n in get_json(url).get("news", [])]
    return obtenir(f"yahoo:news:{sym}", 1800, "Yahoo Finance", charger)
