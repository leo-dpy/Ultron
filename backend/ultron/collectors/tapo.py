"""Lumières Tapo (ruban L900, ampoule L530) pilotées en local sur le réseau de la maison.
L'API locale Tapo demande l'email et le mot de passe du compte Tapo (TAPO_EMAIL / TAPO_PASSWORD, jamais dans Git)."""
from __future__ import annotations

import asyncio

from .. import config

# clé Ultron -> (méthode du client tapo, variable d'IP, IP par défaut)
LAMPES = {"led": ("l900", "TAPO_LED_IP", "192.168.1.10"), "ampoule": ("l530", "TAPO_AMPOULE_IP", "192.168.1.11")}
# couleur -> (teinte, saturation) ; None = blanc (température de couleur)
TEINTES = {"blanc": None, "rouge": (0, 100), "vert": (120, 100), "bleu": (230, 100), "jaune": (48, 100), "violet": (280, 100)}


def configure() -> bool:
    return bool(config.env("TAPO_EMAIL") and config.env("TAPO_PASSWORD"))


async def _lampe(cle: str):
    import tapo
    methode, var, defaut = LAMPES[cle]
    client = tapo.ApiClient(config.env("TAPO_EMAIL"), config.env("TAPO_PASSWORD"), timeout_s=6)
    return await getattr(client, methode)(config.env(var, defaut))


def _couleur(info) -> str:
    if getattr(info, "color_temp", 0):
        return "blanc"
    h, s = getattr(info, "hue", None), getattr(info, "saturation", None)
    if h is None or not s:
        return "blanc"
    return min((k for k, v in TEINTES.items() if v), key=lambda k: min(abs(TEINTES[k][0] - h), 360 - abs(TEINTES[k][0] - h)))


def _executer(coro_fn, delai: float):
    """asyncio.run, même appelé depuis une route async (alors dans un thread à part)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(asyncio.wait_for(coro_fn(), delai))
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(1) as ex:
        return ex.submit(lambda: asyncio.run(asyncio.wait_for(coro_fn(), delai))).result()


def etats() -> dict[str, dict | None]:
    """État des lampes depuis le cache (rendu tout de suite, relu en fond toutes les 30 s)."""
    from . import obtenir
    d = obtenir("tapo:etats", 30, "Tapo", lire_etats)
    return d.valeur if d.ok and d.valeur else {c: None for c in LAMPES}


def _noter(cle: str, allume: bool, couleur: str) -> None:
    """Après un ordre : met le cache à jour sans relire les lampes (pas d'attente)."""
    from .. import db
    c = db.cache_stale("tapo:etats")
    val = dict(c[0]) if c and c[0] else {k: None for k in LAMPES}
    ancien = val.get(cle) or {}
    val[cle] = {"allume": allume, "couleur": couleur or ancien.get("couleur", "")}
    db.cache_put("tapo:etats", val, 30)


def lire_etats() -> dict[str, dict | None]:
    """État réel des deux lampes, lu en parallèle (None si une lampe ne répond pas)."""
    async def une(cle):
        try:
            info = await asyncio.wait_for((await _lampe(cle)).get_device_info(), 6)
            return {"allume": bool(info.device_on), "couleur": _couleur(info)}
        except Exception:  # noqa: BLE001
            return None

    async def toutes():
        res = await asyncio.gather(*(une(c) for c in LAMPES))
        return dict(zip(LAMPES, res))
    try:
        return _executer(toutes, 9)
    except Exception:  # noqa: BLE001
        return {c: None for c in LAMPES}


def commander(cle: str, action: str, couleur: str = "") -> None:
    async def faire():
        l = await _lampe(cle)
        if action == "couleur":
            t = TEINTES[couleur]
            if t is None:
                await l.set_color_temperature(4000)
            else:
                await l.set_hue_saturation(*t)
            await l.on()
        elif action == "on":
            await l.on()
        else:
            await l.off()
    _executer(faire, 10)
    _noter(cle, action != "off", couleur if action == "couleur" else "")
