"""Epic Games Store artwork, found through egdata.app (not run by Epic)."""
from urllib.parse import quote, urlencode

INFO = {"kind": "webservice", "version": "v0.02", "id": "epic", "order": 4, "group": "assets", "source": "Epic", "name": "Epic Games", "art": True,
        "about": "Artwork found through egdata.app, a community database of the Epic Games Store (not run by Epic). No key needed."}

def epic_images(offer):
    by = {i.get("type"): i.get("url") for i in offer.get("keyImages") or []}
    first = lambda *types: next((by[t] for t in types if by.get(t)), "")
    wide = first("DieselStoreFrontWide", "OfferImageWide", "DieselGameBox")
    return {"cover": first("DieselGameBoxTall", "OfferImageTall", "DieselStoreFrontTall"), "wide": wide,
            "background": wide, "logo": first("DieselGameBoxLogo", "ProductLogo")}

def job(core, q, art):
    if not art or "://" in q: return None
    def run(tried):
        url = "https://api.egdata.app/v1/search?" + urlencode({"title": q, "offerType": "BASE_GAME", "limit": 6, "fields": "card"})
        return [core.helper("pages").row("Epic", x["id"], x["title"], epic_images(x).get("wide")) for x in core.fetch(url).get("data", [])]
    return "Searching egdata.app", run

def art(core, gid, ref, missing=False, force=False):
    if gid in core.MOVING: raise ValueError("This game is being moved.")
    links = epic_images(core.fetch("https://api.egdata.app/offers/" + quote(str(ref), safe="")))
    return core.helper("pages").save_links(core, gid, "epic", ref, links, missing)
