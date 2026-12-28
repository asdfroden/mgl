"""Keeps the mgl library in step with the games installed in Steam. Only reads Steam's files."""
import os, re, threading, time, uuid
from pathlib import Path

VERSION = "v0.05"  # its own count: up one step for every edit to this file
INFO = {"kind": "integration", "id": "steam", "name": "Steam Integration", "version": "v0.05"}
BUSY = threading.Lock()
TOOLS = re.compile(r"^(steamworks |steam linux runtime|proton( |-|$)|steamvr$)", re.I)  # not games

def steam_root(core):
    places = []
    if os.environ.get("MGL_STEAM"): places.append(os.environ["MGL_STEAM"])
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                places.append(winreg.QueryValueEx(key, "SteamPath")[0])
        except OSError: pass
        places += [os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Steam")]
    else: places += [str(Path.home() / ".steam/steam"), str(Path.home() / ".local/share/Steam")]
    places += [str(Path(l["path"]).parent) for l in core.db["settings"].get("launchers", [])
               if l.get("path", "").lower().endswith("steam.exe")]
    return next((Path(p) for p in places if (Path(p) / "steamapps").is_dir()), None)

def libraries(root):
    found = [root]
    try: text = (root / "steamapps" / "libraryfolders.vdf").read_text("utf-8", "replace")
    except OSError: return found
    for value in re.findall(r'"path"\s+"((?:[^"\\]|\\.)*)"', text):
        path = Path(value.replace("\\\\", "\\"))
        if all(key(path) != key(x) for x in found): found.append(path)
    return found

def key(path):
    """One spelling per folder, following any folder link a move left behind."""
    return os.path.normcase(os.path.realpath(str(path)))

def installed(root):
    apps = {}
    for library in libraries(root):
        for manifest in (library / "steamapps").glob("appmanifest_*.acf"):
            try: text = manifest.read_text("utf-8", "replace")
            except OSError: continue
            f = dict(re.findall(r'"(appid|name|installdir|StateFlags)"\s+"([^"]*)"', text))
            if not f.get("appid", "").isdigit() or not f.get("installdir"): continue
            appid, folder = int(f["appid"]), library / "steamapps" / "common" / f["installdir"]
            ready = bool(int(f.get("StateFlags") or 0) & 4) and folder.is_dir()  # 4: fully installed
            if appid not in apps or ready: apps[appid] = {"name": f.get("name") or f["installdir"], "folder": folder, "ready": ready}
    return apps

def reachable(folder):
    """False when the drive or library holding the folder is away, so nothing is assumed about it."""
    parts = [p.lower() for p in folder.parts]
    if "steamapps" in parts: return Path(*folder.parts[:parts.index("steamapps") + 1]).is_dir()
    return bool(folder.anchor) and os.path.isdir(folder.anchor)

def relocate(game, new):
    """Steam moved the game: point everything that was inside the old folder at the new one."""
    old = Path(game["folder"])
    def moved(value):
        p = Path(value.strip('"'))
        return str(new / p.relative_to(old)) if p.is_absolute() and old in p.parents else value
    game["folder"] = str(new)
    game["art"] = {k: moved(v) for k, v in game.get("art", {}).items()}
    if game.get("service_cmd"): game["service_cmd"] = moved(game["service_cmd"])
    for tool in game.get("tools", []): tool["target"] = moved(tool.get("target", ""))
    game.pop("link", None)

def new_game(core, appid, app):
    folder = app["folder"].resolve()
    exe = core.guess_exe(str(folder))["exe"]
    game = {"id": uuid.uuid4().hex[:10], "name": app["name"], "folder": str(folder),
            "exe": str(Path(exe).relative_to(folder)) if exe else "", "art": {}, "launcher": "",
            "service_cmd": f"steam://rungameid/{appid}", "launch_mode": "service", "service": "Steam",
            "steam_appid": appid, "steam_managed": appid, "store": core.store_page(appid, app["name"]),
            "icon_checked": True}
    return game

def scan(core):
    """What Steam has that mgl hasn't caught up with. Follows moved games; adds and marks nothing."""
    root = steam_root(core)
    if not root: return False, {}, {}
    apps, changed = installed(root), False
    here = {key(app["folder"]): appid for appid, app in apps.items()}
    new, gone, tracked = {}, {}, set()
    excluded = {int(i) for i in core.db.get("steam_excluded", {})}
    for game in core.db["games"]:
        folder = Path(game["folder"])
        appid = game.get("steam_managed") or here.get(key(folder))
        if not appid: continue
        tracked.add(appid)
        if appid in excluded: continue
        app = apps.get(appid)
        if app and app["ready"]:
            if key(app["folder"]) != key(folder):
                relocate(game, app["folder"].resolve()); changed = True
            if game.get("steam_managed") != appid:
                game["steam_managed"] = game["steam_appid"] = appid; changed = True
            if not game.get("steam_missing"):
                if game.pop("steam_skip", False): changed = True
            elif not game.get("steam_skip"): new[appid] = game["name"]
        elif not app and game.get("steam_managed") and reachable(folder):
            if game.get("steam_missing"):
                if game.pop("steam_skip", False): changed = True
            elif not game.get("steam_skip"): gone[appid] = game["name"]
    ignored = set(core.db.get("steam_ignored", []))
    if ignored and all((x / "steamapps").is_dir() for x in libraries(root)) and ignored - set(apps):
        ignored &= set(apps)  # uninstalled since: ask again if it comes back
        core.db["steam_ignored"] = sorted(ignored); changed = True
    for appid, app in apps.items():
        if app["ready"] and appid not in tracked | ignored | excluded and not TOOLS.match(app["name"]): new[appid] = app["name"]
    return changed, new, gone

def listed(found):
    return [{"appid": i, "name": n} for i, n in sorted(found.items(), key=lambda x: x[1].lower())]

def sync(core):
    """Returns the installs and uninstalls waiting for an answer."""
    quiet = {"changed": False, "pending": {"installed": [], "uninstalled": []}}
    if "steam" in core.db.get("disabled", []) or core.MOVING or not BUSY.acquire(blocking=False): return quiet
    try:
        with core.LOCK:
            if core.MOVING: return quiet
            changed, new, gone = scan(core)
            if changed: core.save()
        if not core.db.get("steam_notify", True): new, gone = {}, {}
        return {"changed": changed, "pending": {"installed": listed(new), "uninstalled": listed(gone)}}
    finally: BUSY.release()

def apply(core, yes, no):
    """yes goes into the library. no is remembered, so it isn't asked again until Steam changes."""
    if core.MOVING: raise ValueError("A game is moving. Try again after it finishes.")
    with BUSY:
        root = steam_root(core)
        if not root: raise ValueError("Steam wasn't found.")
        apps = installed(root)
        with core.LOCK: _, new, gone = scan(core)
        have = {g.get("steam_managed") for g in core.db["games"]}
        games = [new_game(core, i, apps[i]) for i in yes["installed"] if i in new and i not in have]
        with core.LOCK:
            for game in core.db["games"]:
                appid = game.get("steam_managed")
                if appid in new and game.get("steam_missing"):
                    if appid in yes["installed"]: game.pop("steam_missing")
                    elif appid in no["installed"]: game["steam_skip"] = True
                elif appid in gone:
                    if appid in yes["uninstalled"]: game["steam_missing"] = True
                    elif appid in no["uninstalled"]: game["steam_skip"] = True
            skipped = {i for i in no["installed"] if i in new and i not in have}
            core.db["steam_ignored"] = sorted((set(core.db.get("steam_ignored", [])) | skipped) - set(yes["installed"]))
            for game in games:
                core.db["games"].append(game)
                try: core.exe_icon(game)
                except (OSError, ValueError): pass
            core.save()
    return {}

def state(core):
    root = steam_root(core)
    return {"version": VERSION, "root": str(root or ""), "libraries": [str(x) for x in libraries(root)] if root else [],
            "installed": sum(a["ready"] and not TOOLS.match(a["name"]) for a in installed(root).values()) if root else 0,
            "enabled": "steam" not in core.db.get("disabled", []), "notify": core.db.get("steam_notify", True),
            "removed": len(core.db.get("steam_ignored", [])), "games": games(core, root)}

def games(core, root):
    """Every Steam game that can be excluded: the installed ones, and excluded ones even if uninstalled."""
    excluded = {int(i): n for i, n in core.db.get("steam_excluded", {}).items()}
    found = {i: a["name"] for i, a in installed(root).items() if not TOOLS.match(a["name"])} if root else {}
    found.update({g["steam_managed"]: g["name"] for g in core.db["games"] if g.get("steam_managed")})
    return [{"appid": i, "name": n, "excluded": i in excluded}
            for i, n in sorted({**excluded, **found}.items(), key=lambda x: x[1].lower())]

def option(core, name, appid=None):
    listed_ = {x["appid"]: x["name"] for x in games(core, steam_root(core))} if name == "exclude" else {}
    with core.LOCK:
        if name == "enabled": core.db["disabled"] = sorted(set(core.db.get("disabled", [])) ^ {"steam"})
        elif name == "notify": core.db["steam_notify"] = not core.db.get("steam_notify", True)
        elif name == "exclude" and int(appid) in listed_:
            excluded = dict(core.db.get("steam_excluded", {}))
            if excluded.pop(str(int(appid)), None) is None: excluded[str(int(appid))] = listed_[int(appid)]
            core.db["steam_excluded"] = excluded
        elif name == "restore": core.db.pop("steam_ignored", None)
        core.save()
    return state(core)

def move(core, gid):
    """Steam has no command that starts a move, so this opens the game's Properties window in Steam."""
    appid = core.find(gid).get("steam_managed")
    if not appid: raise ValueError("Steam doesn't manage this game.")
    core.through_service(f"steam://gameproperties/{int(appid)}")
    return {}
