"""Artwork from GOG's store."""
from urllib.parse import urlencode

INFO = {"kind": "webservice", "version": "v0.02", "id": "gog", "order": 3, "group": "assets", "source": "GOG", "name": "GOG Galaxy", "art": True,
        "about": "Cover, background and wide art from GOG's store. No key needed."}

def job(core, q, art):
    if not art or "://" in q: return None
    def run(tried):
        url = "https://catalog.gog.com/v1/catalog?" + urlencode({"query": "like:" + q, "limit": 6, "productType": "in:game,pack"})
        return [core.helper("pages").row("GOG", x["id"], x["title"], x.get("coverHorizontal")) for x in core.fetch(url).get("products", [])]
    return "Searching the GOG catalog", run

def art(core, gid, ref, missing=False, force=False):
    if gid in core.MOVING: raise ValueError("This game is being moved.")
    x = core.fetch(f"https://api.gog.com/v2/games/{int(ref)}").get("_links", {})
    href = lambda k: (x.get(k) or {}).get("href", "")
    links = {"cover": href("boxArtImage"), "background": href("galaxyBackgroundImage") or href("backgroundImage"), "wide": href("logo")}
    return core.helper("pages").save_links(core, gid, "gog", ref, links, missing)
