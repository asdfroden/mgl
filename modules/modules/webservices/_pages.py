"""Reads game pages. Shared by the web services that have no search to ask."""
import hashlib, html, re
from urllib.parse import urlparse
from urllib.request import Request, urlopen

INFO = {"kind": "helper", "id": "pages", "name": "Page reader", "version": "v0.02"}
plain_name = lambda s: "".join(c for c in s.lower() if c.isalnum())

def ea_parse(text):
    """Name, details and artwork links from one ea.com game page."""
    meta, logos = {}, []
    for tag in re.findall(r"<(?:meta|img)\b[^>]*>", text, re.I):
        a = {k.lower(): html.unescape(v or w) for k, v, w in re.findall(r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag)}
        if tag[1:5].lower() == "meta": meta.setdefault(a.get("property") or a.get("name") or "", a.get("content", ""))
        elif "logo" in a.get("alt", "").lower(): logos.append((a["alt"], a.get("src", "")))
    name = re.sub(r"^Buy\s+|\s*[|\u2013-]\s*(Electronic Arts|EA|Official).*$|\s+(Features|Official Site)$", "", meta.get("og:title", "")).strip()
    body = re.sub(r"<(script|style)\b.*?</\1>", " ", text, flags=re.I | re.S)
    lines = [t for t in (html.unescape(x).strip() for x in re.sub(r"<[^>]*>", "\n", body).split("\n")) if t]
    after = lambda label: next((lines[i + 1] for i, t in enumerate(lines[:-1]) if t.lower() == label), "")
    genre, date = after("base game"), after("release date").split(" - ")[0].strip()
    art = meta.get("og:image", "")
    logo = next((src for alt, src in logos if plain_name(name) and plain_name(name) in plain_name(alt) and src.startswith("https://")), "")
    return {"name": name, "art": art if art.startswith("https://") else "", "logo": logo,
            "description": meta.get("og:description", "") or meta.get("description", ""),
            "developer": after("developer")[:80], "publisher": after("publisher")[:80],
            "genre": genre if len(genre) < 40 and genre.lower() != "available on" else "",
            "releases": [{"date": date, "region": "", "platform": "PC"}] if re.search(r"\b(19|20)\d\d\b", date) and len(date) < 30 else []}

def on_host(url, hosts):
    u = urlparse(url)
    return u.scheme == "https" and any(u.hostname == h or (u.hostname or "").endswith("." + h) for h in hosts)

def web_get(url, limit=30_000_000):
    if not url.startswith("https://"): raise OSError("not https")
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0 mgl", "Accept-Language": "en-US,en"}), timeout=15) as r:
        return r.read(limit)

def web_page(hosts, link):
    if not on_host(link, hosts): raise ValueError(f"Paste a {hosts[-1]} page link.")
    try: page = ea_parse(web_get(link, 6_000_000).decode("utf-8", "replace"))
    except OSError: raise ValueError("That page couldn't be read. The site may block apps.")
    if not page["name"] or not page["art"]: raise ValueError("That page has no artwork mgl can read.")
    return page

def row(source, mid, name, image="", year=""):
    return {"source": source, "id": mid, "name": name, "image": image or "", "year": year}

def save_links(core, gid, tag, ref, links, missing):
    key = hashlib.sha1(str(ref).encode()).hexdigest()[:10]
    return core.save_art(gid, f"{tag}_{key}", {k: v for k, v in links.items() if v}, web_get, False, missing)
