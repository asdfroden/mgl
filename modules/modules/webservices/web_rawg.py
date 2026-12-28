"""RAWG game search and details. Needs your own key."""
from urllib.parse import urlencode

INFO = {"kind": "webservice", "version": "v0.02", "id": "rawg", "order": 7, "group": "apis", "source": "RAWG", "name": "RAWG", "info": True, "key": "https://rawg.io/apidocs",
        "about": "Game search and details.", "site": "https://rawg.io"}

def ask(core, path, **params):
    return core.fetch(f"https://api.rawg.io/api/{path}?" + urlencode({"key": core.db.get("rawg", ""), **params}))

def job(core, q, art):
    if art or "://" in q or not core.db.get("rawg"): return None
    def run(tried):
        return [core.helper("pages").row("RAWG", x["id"], x["name"], x.get("background_image"), (x.get("released") or "")[:4])
                for x in ask(core, "games", search=q, page_size=8).get("results", [])]
    return "Searching rawg.io", run

def details(core, mid):
    x, dates = ask(core, f"games/{int(mid)}"), {}
    for p in x.get("platforms") or []:
        day = p.get("released_at") or x.get("released")
        if day: dates.setdefault(day, []).append(p["platform"]["name"])
    names = lambda key: [c["name"] for c in x.get(key) or []]
    return {"description": x.get("description_raw", ""), "developer": "\n".join(names("developers")),
            "publisher": "\n".join(names("publishers")), "genre": "\n".join(names("genres")),
            "releases": [{"date": d, "region": "", "platform": ", ".join(p)} for d, p in sorted(dates.items())]}
