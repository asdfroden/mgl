"""EA has no public API, so this reads the game pages on ea.com."""
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
from urllib.request import Request, urlopen

INFO = {"kind": "webservice", "version": "v0.02", "id": "ea", "order": 5, "group": "assets", "source": "EA", "name": "EA App", "info": True, "art": True,
        "about": "Game details and artwork read from ea.com. No key needed.", "site": "https://www.ea.com", "store": "{id}",
        "hint": "For an EA game that isn't found, paste its ea.com page link in the box."}

EA_LINK = re.compile(r"(?:https?://)?(?:www\.)?ea\.com(?:/[a-z]{2}(?:-[a-z]{2,4})?)?/games/([a-z0-9-]+)/([a-z0-9-]+)(?:[/?#]\S*)?", re.I)

def ea_get(url, limit=6_000_000):
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0 mgl", "Accept-Language": "en-US,en"}), timeout=12) as r:
        host = urlparse(r.geturl()).hostname or ""
        if host != "ea.com" and not host.endswith(".ea.com"): raise OSError("left ea.com")
        return r.read(limit)

def read_page(core, link):
    pages = core.helper("pages")
    m = EA_LINK.fullmatch(link.strip())
    if not m: raise ValueError("Enter a game page link like https://www.ea.com/games/it-takes-two/it-takes-two")
    base = f"https://www.ea.com/games/{m[1].lower()}/{m[2].lower()}"
    for url in (base + "/buy", base):  # the buy page lists publisher and release date
        try: page = pages.ea_parse(ea_get(url).decode("utf-8", "replace"))
        except OSError: continue
        if page["name"]: return {**page, "link": base}
    raise ValueError("Couldn't read that page on ea.com. Check the link and your connection.")

def find_page(core, q, tried):
    """EA has no search to ask, so this tries the addresses a game of this name would have."""
    pages = core.helper("pages")
    words = re.sub(r"[^a-z0-9]+", " ", re.sub(r"['\u2019\u2122\u00ae]", "", q.lower())).split()
    if not words: return None
    slug = "-".join(words)
    pairs = [(slug, slug)] + [("-".join(words[:n]), slug) for n in range(min(len(words) - 1, 4), 0, -1)]
    if words[:2] == ["ea", "sports"] and len(words) > 3: pairs.insert(0, ("-".join(words[:3]), "-".join(words[2:])))
    checked = []
    def attempt(pair):
        base = f"https://www.ea.com/games/{pair[0]}/{pair[1]}"
        checked.append(pair)
        tried(len(checked), len(pairs))
        try: page = pages.ea_parse(ea_get(base).decode("utf-8", "replace"))
        except OSError: return None
        return {**page, "link": base} if pages.plain_name(page["name"]) == pages.plain_name(q) else None
    with ThreadPoolExecutor(6) as pool:
        return next((x for x in pool.map(attempt, pairs) if x), None)

def job(core, q, art):
    link = bool(EA_LINK.fullmatch(q))
    def run(tried):
        x = read_page(core, q) if link else find_page(core, q, tried)
        if not x: return []
        image = x["art"] + ("&" if "?" in x["art"] else "?") + "w=160" if x["art"] else ""
        return [core.helper("pages").row("EA", x["link"], x["name"], image)]
    return "Reading the page you linked" if link else "Looking for the game's page on ea.com", run

def details(core, mid):
    x = read_page(core, str(mid))
    return {k: x[k] for k in ("description", "developer", "publisher", "genre", "releases")}

def linked(game):
    match = game.get("match") or {}
    return match.get("source") == "EA" and match.get("id")

def art(core, gid, ref, missing=False, force=False):
    """The cover is cut from the key art, since EA's pages have no box art of a set shape."""
    if gid in core.MOVING: raise ValueError("This game is being moved.")
    page = read_page(core, ref)
    links, art = {}, page["art"].split("?")[0]
    if art:
        crop = "?im=AspectCrop=({},{}),xPosition=0.5,yPosition=0.5&w={}"
        links = {"cover": art + crop.format(2, 3, 600), "background": art, "wide": art + crop.format(92, 43, 920)}
    if page["logo"]: links["logo"] = page["logo"].split("?")[0]
    return core.save_art(gid, "ea_" + core.helper("pages").plain_name(page["link"].rsplit("/", 1)[1])[:40], links, ea_get, force, missing)
