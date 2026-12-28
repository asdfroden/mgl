"""Battle.net artwork from a page link you paste; the site has no search to ask."""

INFO = {"kind": "webservice", "version": "v0.02", "id": "battlenet", "order": 2, "group": "assets", "source": "Battle.net", "name": "Battle.net", "art": True,
        "about": "Background and wide art from a blizzard.com or battle.net page link you paste. No key needed.",
        "hint": "For Battle.net, paste the game's page link in the box."}

HOSTS = ("battle.net", "blizzard.com")

def job(core, q, art):
    pages = core.helper("pages")
    if not art or not pages.on_host(q, HOSTS): return None
    return "Reading the page you linked", lambda tried: [pages.row("Battle.net", q, pages.web_page(HOSTS, q)["name"])]

def art(core, gid, ref, missing=False, force=False):
    pages = core.helper("pages")
    if gid in core.MOVING: raise ValueError("This game is being moved.")
    picture = pages.web_page(HOSTS, str(ref))["art"]
    return pages.save_links(core, gid, "bnet", ref, {"background": picture, "wide": picture}, missing)
