"""Lance `claude -p` depuis le dossier d'un mode et suit ses étapes en direct.

Claude Code tourne avec l'abonnement Pro de Léo : ANTHROPIC_API_KEY est retirée
de l'environnement à chaque appel pour ne jamais basculer sur l'API payante.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from . import config

MS365 = "mcp__claude_ai_Microsoft_365__"


@dataclass(frozen=True)
class Mode:
    cle: str            # nom du dossier dans modes/
    nom: str            # ULTRON / VISION / JARVIS / FRIDAY
    outils: tuple[str, ...] = ()

    def dossier(self):
        """Dossier de travail de Claude. L'Excel travaille dans les données d'Ultron (modifiables par le
        service) : l'envoi vers OneDrive n'accepte qu'un fichier pris dans ce dossier."""
        if self.cle != "excel":
            return config.MODES_DIR / self.cle
        d = config.DATA_DIR / "excel"
        d.mkdir(parents=True, exist_ok=True)
        (d / "CLAUDE.md").write_text((config.MODES_DIR / "excel" / "CLAUDE.md").read_text(encoding="utf-8"), encoding="utf-8")
        return d


MODES: dict[str, Mode] = {
    "accueil": Mode("accueil", "ULTRON"),
    "candidatures": Mode("candidatures", "ULTRON",
                         (f"{MS365}read_resource", f"{MS365}sharepoint_search", "WebFetch", "WebSearch")),
    "foot": Mode("foot", "VISION",
                 ("Bash(./tools/get_standings.sh:*)", "Bash(./tools/get_schedule.sh:*)",
                  "Bash(./tools/get_match_stats.sh:*)", "WebSearch")),
    "domotique": Mode("domotique", "JARVIS", ("Bash(./tools/switchbot.sh:*)",)),
    "bourse": Mode("bourse", "FRIDAY", ("Bash(./tools/etf.sh:*)", "WebSearch", "WebFetch")),
    "veille": Mode("veille", "ULTRON", ("WebSearch", "WebFetch")),
    # écriture Excel : lecture du fichier, script local, un seul envoi (rien d'autre)
    "excel": Mode("excel", "ULTRON", (f"{MS365}read_resource", f"{MS365}sharepoint_update_file",
                                      f"Bash({config.MODES_DIR / 'excel' / 'tools' / 'excel_maj.sh'}:*)")),
}

_SEM = asyncio.Semaphore(2)   # pas plus de 2 Claude en même temps (quota Pro, RAM du CT)


@dataclass
class Resultat:
    texte: str = ""
    duree_ms: int | None = None
    erreur: str = ""
    etapes: list[str] = field(default_factory=list)


def libelle_outil(nom: str, entree: dict) -> str:
    """Étape lisible à partir d'un appel d'outil de Claude."""
    if nom == "Bash":
        cmd = str(entree.get("command", ""))
        try:
            parts = shlex.split(cmd)
        except ValueError:
            parts = cmd.split()
        if parts:
            parts[0] = os.path.basename(parts[0])
        return "Outil : " + " ".join(parts)[:90]
    if nom == "WebSearch":
        return "Recherche web : " + str(entree.get("query", ""))[:80]
    if nom == "WebFetch":
        url = str(entree.get("url", ""))
        hote = re.sub(r"^https?://([^/]+).*$", r"\1", url)
        return "Lecture de " + hote[:80]
    if nom.startswith(MS365):
        return "OneDrive : lecture" if "read" in nom else "OneDrive : recherche"
    return "Outil : " + nom.split("__")[-1]


def modele_pour(page: str, mode: str = "") -> str:
    """Haiku : Jarvis (domotique) et la relecture de l'Excel (simple extraction).
    Sonnet : Vision, Friday, les questions d'accueil et tout le reste des candidatures. Jamais Opus."""
    if mode == "domotique" or page == "excel":
        return config.env("ULTRON_MODELE_LEGER", "haiku")
    return config.env("ULTRON_MODELE", "sonnet")


def commande(mode: Mode, prompt: str, modele: str = "") -> list[str]:
    cmd = [config.CLAUDE_BIN, "-p", prompt, "--output-format", "stream-json", "--verbose"]
    if modele:
        cmd += ["--model", modele]
    cmd += ["--disallowedTools", "Agent", "Task"]           # pas de sous-agents : ils multiplient le quota
    if mode.outils:
        cmd += ["--allowedTools", *mode.outils]
    return cmd


async def lancer(mode_cle: str, prompt: str,
                 sur_etape: Callable[[str], Awaitable[None]] | None = None, modele: str = "") -> Resultat:
    mode = MODES[mode_cle]
    res = Resultat()
    envi = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    async with _SEM:
        try:
            proc = await asyncio.create_subprocess_exec(
                *commande(mode, prompt, modele),
                cwd=str(mode.dossier()), env=envi,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                limit=8 * 1024 * 1024,
            )
        except FileNotFoundError:
            res.erreur = "Claude Code introuvable sur le serveur."
            return res

        async def lire() -> None:
            assert proc.stdout
            async for brut in proc.stdout:
                try:
                    ev = json.loads(brut)
                except ValueError:
                    continue
                if ev.get("type") == "assistant":
                    for bloc in ev.get("message", {}).get("content", []) or []:
                        if bloc.get("type") == "tool_use":
                            etape = libelle_outil(bloc.get("name", ""), bloc.get("input") or {})
                            res.etapes.append(etape)
                            if sur_etape:
                                await sur_etape(etape)
                elif ev.get("type") == "result":
                    res.texte = str(ev.get("result") or "").strip()
                    res.duree_ms = ev.get("duration_ms")
                    if ev.get("is_error"):
                        res.erreur = res.texte or "Claude a renvoyé une erreur."

        try:
            await asyncio.wait_for(lire(), timeout=config.CLAUDE_TIMEOUT)
            await proc.wait()
        except asyncio.TimeoutError:
            proc.kill()
            res.erreur = f"Pas de réponse au bout de {config.CLAUDE_TIMEOUT} s."
            return res
        if proc.returncode and not res.texte and not res.erreur:
            err = (await proc.stderr.read()).decode(errors="replace").strip() if proc.stderr else ""
            res.erreur = "Claude s'est arrêté : " + (err.splitlines()[-1] if err else f"code {proc.returncode}")
        if not res.texte and not res.erreur:
            res.erreur = "Réponse vide."
    return res


# --- Lecture des réponses -----------------------------------------------------

_BLOC = re.compile(r"```(json|action)\s*\n(.*?)```", re.S)


def extraire_json(texte: str) -> tuple[str, list[dict]]:
    """Sépare le texte et les blocs ```json / ```action que Claude ajoute à la fin."""
    blocs: list[dict] = []
    for _, corps in _BLOC.findall(texte):
        try:
            val = json.loads(corps)
        except ValueError:
            continue
        blocs.extend(val if isinstance(val, list) else [val])
    return _BLOC.sub("", texte).strip(), blocs


def premier_json(texte: str) -> dict | list | None:
    """Premier objet JSON d'une réponse (bloc ``` ou texte brut)."""
    _, blocs = extraire_json(texte)
    if blocs:
        return blocs[0] if len(blocs) == 1 else blocs
    m = re.search(r"[\[{].*[\]}]", texte, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except ValueError:
            return None
    return None
