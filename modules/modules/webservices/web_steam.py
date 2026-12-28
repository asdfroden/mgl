"""Steam store search, game details and artwork."""
import html, re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

INFO = {"kind": "webservice", "version": "v0.02", "id": "steam", "order": 6, "group": "assets", "source": "Steam", "name": "Steam", "info": True, "art": True,
        "about": "Search, game details and artwork from the Steam store. No key needed.",
        "site": "https://store.steampowered.com", "store": "https://store.steampowered.com/app/{id}/{slug}/"}

def job(core, q, art):
    if "://" in q: return None
    def run(tried):
        url = "https://store.steampowered.com/api/storesearch/?" + urlencode({"term": q, "cc": "us", "l": "english"})
        return [core.helper("pages").row("Steam", x["id"], x["name"], x.get("tiny_image")) for x in core.fetch(url).get("items", [])[:8]]
    return "Searching the Steam store", run

def details(core, mid):
    x = core.fetch("https://store.steampowered.com/api/appdetails?" + urlencode({"appids": int(mid), "l": "english"}))[str(int(mid))]
    if not x.get("success"): raise ValueError("Steam has no details for this game.")
    x = x["data"]
    date = x.get("release_date", {})
    return {"description": html.unescape(x.get("short_description", "")),
            "developer": "\n".join(x.get("developers", [])), "publisher": "\n".join(x.get("publishers", [])),
            "genre": "\n".join(c["description"] for c in x.get("genres", [])),
            "releases": [] if date.get("coming_soon") or not date.get("date") else [{"date": date["date"], "region": "", "platform": "PC"}]}

def linked(game):
    """The Steam app this game already points to, if any."""
    match = game.get("match") or {}
    command = re.match(r"steam://rungameid/(\d+)", game.get("service_cmd") or "")
    return game.get("steam_appid") or (match.get("source") == "Steam" and match.get("id")) or (command and command[1])

def art(core, gid, ref, missing=False, force=False):
    """Downloads Steam's artwork into empty slots, replacing only art an earlier match downloaded."""
    g, appid, got = core.find(gid), int(ref), {}
    if gid in core.MOVING: raise ValueError("This game is being moved.")
    ours = core.art_rule(g, force, missing)
    if appid:
        base = f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/"
        links = {"cover": base + "library_600x900_2x.jpg", "background": base + "library_hero.jpg",
                 "logo": base + "logo.png", "wide": base + "header.jpg"}
        try: links["wide"] = core.fetch("https://store.steampowered.com/api/appdetails?" + urlencode({"appids": appid}))[str(appid)]["data"]["header_image"]
        except (ValueError, KeyError): pass
        for slot, link in links.items():
            if not ours(slot): continue
            try:
                with urlopen(Request(link, headers={"User-Agent": "mgl"}), timeout=20) as r: data = r.read()
            except OSError: continue
            name = f"steam_{appid}_{slot}" + (".png" if slot == "logo" else ".jpg")
            (core.gdir(gid)).mkdir(parents=True, exist_ok=True)
            (core.gdir(gid) / name).write_bytes(data)
            got[slot] = name
    return core.keep_art(gid, got, force, missing)
