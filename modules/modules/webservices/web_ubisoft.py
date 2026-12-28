"""Ubisoft Connect artwork from a page link you paste; the site has no search to ask."""

INFO = {"kind": "webservice", "version": "v0.02", "id": "ubisoft", "order": 1, "group": "assets", "source": "Ubisoft", "name": "Ubisoft Connect", "art": True,
        "about": "Background and wide art from a ubisoft.com page link you paste. No key needed.",
        "hint": "For Ubisoft Connect, paste the game's page link in the box."}

HOSTS = ("ubisoft.com", "ubi.com")

def job(core, q, art):
    pages = core.helper("pages")
    if not art or not pages.on_host(q, HOSTS): return None
    return "Reading the page you linked", lambda tried: [pages.row("Ubisoft", q, pages.web_page(HOSTS, q)["name"])]

def art(core, gid, ref, missing=False, force=False):
    pages = core.helper("pages")
    if gid in core.MOVING: raise ValueError("This game is being moved.")
    picture = pages.web_page(HOSTS, str(ref))["art"]
    return pages.save_links(core, gid, "ubi", ref, {"background": picture, "wide": picture}, missing)
