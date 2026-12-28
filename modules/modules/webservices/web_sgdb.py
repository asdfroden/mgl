"""SteamGridDB artwork browser. Needs your own key."""
import hashlib
from pathlib import Path
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

INFO = {"kind": "webservice", "version": "v0.02", "id": "sgdb", "order": 8, "group": "apis", "source": "SteamGridDB", "name": "SteamGridDB", "key": "https://www.steamgriddb.com/profile/preferences/api",
        "about": "Browse and pick artwork for each slot.", "button": "Browse SteamGridDB"}

KINDS = {"cover": "grids/game/{}?dimensions=600x900", "wide": "grids/game/{}?dimensions=460x215,920x430",
         "background": "heroes/game/{}", "logo": "logos/game/{}", "icon": "icons/game/{}"}

def ask(core, path):
    if not core.db.get("sgdb"): raise ValueError("Add your SteamGridDB key in Global Settings, Modules.")
    return core.fetch("https://www.steamgriddb.com/api/v2/" + path, headers={"Authorization": "Bearer " + core.db["sgdb"]}).get("data", [])

def pick(core, gid, slot, link):
    core.find(gid)
    url = urlparse(link)
    ext = Path(url.path).suffix.lower()
    if slot not in KINDS or url.scheme != "https" or not (url.hostname or "").endswith(".steamgriddb.com") or ext not in core.IMG:
        raise ValueError("That image can't be used.")
    try:
        with urlopen(Request(link, headers={"User-Agent": "mgl"}), timeout=30) as r: data = r.read()
    except OSError: raise ValueError("Couldn't download that image.")
    with core.LOCK:
        g = core.find(gid)
        if gid in core.MOVING: raise ValueError("This game is being moved.")
        name, old = f"sgdb_{slot}_{hashlib.sha1(data).hexdigest()[:10]}{ext}", g["art"].get(slot, "")
        (core.gdir(gid)).mkdir(parents=True, exist_ok=True)
        (core.gdir(gid) / name).write_bytes(data)
        if old and old != name and not Path(old).is_absolute(): (core.gdir(gid) / old).unlink(missing_ok=True)
        g["art"][slot] = name
        core.save()
    return {}

ACTIONS = {"search": lambda core, d: ask(core, "search/autocomplete/" + quote(d["q"], safe="")),
           "images": lambda core, d: ask(core, KINDS[d["slot"]].format(int(d["game"]))),
           "pick": lambda core, d: pick(core, d["id"], d["slot"], d["url"])}

SCRIPT = r"""SERVICE_WINDOWS.sgdb=function(g){
  const ask=(action,args)=>api("service_call",{name:"sgdb",action,args});
  let game=0,shots=[],slot="cover";
  const d=modal(`<h3>SteamGridDB: ${esc(g.name)}</h3><div class="row"><input type="text" id="sq" aria-label="Search title" value="${esc(g.name)}"><button id="sgo">Search</button></div><div id="sout"></div><div class="row"><button id="sclose">Done</button></div>`);
  d.className="large";const out=$("#sout");
  const busy=t=>out.innerHTML=`<p class="searching" role="status"><i class="spin" aria-hidden="true"></i><span>${esc(t)}</span></p>`;
  const search=async()=>{const q=$("#sq").value.trim();busy(`Searching SteamGridDB for ${q}…`);const r=await ask("search",{q});out.innerHTML=r.slice(0,8).map(x=>`<div class="row"><button data-game="${x.id}">${esc(x.name)}</button></div>`).join("")||"<p>No matches. Try another title.</p>"};
  const show_=async()=>{busy(`Loading ${SLOTS[slot].toLowerCase()} images from SteamGridDB…`);shots=(await ask("images",{game,slot})).slice(0,24);
    out.innerHTML=`<div class="tabs">${Object.keys(SLOTS).filter(k=>k!=="manual").map(k=>`<button class="seg" data-slot="${k}" aria-pressed="${k===slot}">${SLOTS[k]}</button>`).join("")}</div><div class="cards">${shots.map((x,n)=>`<button data-shot="${n}" aria-label="Use image ${n+1}"><img src="${esc(x.thumb)}" alt="" style="width:100%;max-height:200px;object-fit:contain"></button>`).join("")||"<p>No images for this type.</p>"}</div>`};
  d.onkeydown=e=>{if(e.key==="Enter"&&e.target.id==="sq")search()};
  d.onclick=async e=>{
    const b=e.target.closest("button");if(!b)return;
    if(b.id==="sclose")d.close();
    if(b.id==="sgo")await search();
    if(b.dataset.game){game=+b.dataset.game;await show_()}
    if(b.dataset.slot){slot=b.dataset.slot;await show_()}
    if(b.dataset.shot){await ask("pick",{id:g.id,slot,url:shots[b.dataset.shot].url});db=await api("data");g=db.games.find(x=>x.id===g.id);render();say(SLOTS[slot]+" updated.")}
  };
  search();
};
"""
