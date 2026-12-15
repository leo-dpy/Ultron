"""Captures d'écran des pages (vérification visuelle). Usage : python3 tests/captures.py URL DOSSIER [pages...]"""
import sys

from playwright.sync_api import sync_playwright

base, out = sys.argv[1], sys.argv[2]
pages = sys.argv[3:] or ["/", "/candidatures", "/football", "/domotique", "/bourse"]
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    for theme in ("dark", "light"):
        ctx = b.new_context(viewport={"width": 1600, "height": 1000})
        ctx.add_init_script(f"localStorage.setItem('ultron-theme','{theme}')")
        pg = ctx.new_page()
        errs = []
        pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
        pg.on("pageerror", lambda e: errs.append(str(e)))
        for path in pages:
            pg.goto(base + path, wait_until="networkidle")
            pg.wait_for_timeout(400)
            nom = (path.strip("/").replace("/", "_") or "accueil") + f"-{theme}.png"
            pg.screenshot(path=f"{out}/{nom}")
            print(nom, "erreurs:", [e for e in errs if "fonts.g" not in e][:3])
            errs.clear()
        ctx.close()
    b.close()
