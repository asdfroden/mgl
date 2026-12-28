"""mgl local helper: serves web_nexus.html and does what a browser can't."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import ast, importlib.util, atexit, mmap, base64, configparser, errno, hashlib, html, io, json, os, re, shlex, secrets, shutil, stat, struct, subprocess, sys, tempfile, threading, time, uuid, webbrowser, zipfile, zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, urlencode, quote, unquote
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.client import HTTPException

ROOT = Path(__file__).resolve().parent
HOME = Path(os.environ.get("MGL_HOME") or ROOT.parents[1])  # where your files live; the exe's folder
DATA, LIB, INI = HOME / "assets" / "assets_data.json", HOME / "assets", HOME / "settings.ini"
PICKER = None  # the app window supplies its own file dialogs
BUSY = HOME / "moving.lock"  # tells the tray icon not to quit
RESTART = HOME / "restart.flag"
ICON_DIR = LIB / "assets_icons"
ICON_PNG, ICON_ICO = ICON_DIR / "app_icon.png", ICON_DIR / "app_icon.ico"  # your own program icon
BACKUPS = HOME / "backup"
VERSIONS = HOME / "versions"  # update zips for "Check for updates"
RELEASES = "https://api.github.com/repos/asdfroden/mgl/releases/latest"  # where new versions are published
HTTPD, AGAIN = None, False
PORT, TOKEN = 8777, secrets.token_urlsafe(24)
IMG = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".bmp")
META = ("dir", "genre", "logo_crop", "used_rawg", "used_steam", "used_ea", "steam_appid", "logo_size", "logo_shadow", "shadow_opacity", "shadow_glow", "match", "description", "developer", "publisher", "released", "extra", "color", "order", "logo_pos", "service", "tools", "launch_mode", "service_cmd", "last_played", "link", "sort_name", "releases", "rich", "region", "platform", "collection", "store", "store_status", "mods", "asset_name", "icon_checked", "steam_managed", "steam_missing", "steam_skip")
VERSION, PROGRESS, SEEN = "v0.0.412", {}, set()  # the release; goes up with every one
RELEASED = "2026-12-28"
ENGINE_VERSION = "v0.0.412"  # goes up only when this file changes (the two lines above don't count)
STARTED, PROCS = {}, {}  # launch times, and processes started outside Windows
# documents only: nothing here can run a program when opened
MANUALS = (".pdf", ".epub", ".mobi", ".azw3", ".djvu", ".cbz", ".cbr", ".txt", ".md", ".rtf", ".doc", ".docx", ".odt",
           ".png", ".jpg", ".jpeg", ".webp")
IN_VIEWER = (".pdf", ".txt", ".png", ".jpg", ".jpeg", ".webp")
is_url = lambda v: bool(re.match(r"^(https?://|www\.)\S+$", v, re.I))
SLOTS = ("cover", "background", "logo", "wide", "icon", "manual")
LOCK, MOVING = threading.RLock(), set()
MODULE_DIR = HOME / "modules"
MODULES = {"game_mover": {"name": "Game Mover", "author": "pivotiiii", "exe": "game_mover.exe", "config": "game_mover.json",
                          "url": "https://github.com/pivotiiii/game_mover",
                          "release": "https://api.github.com/repos/pivotiiii/game_mover/releases/latest",
                          "about": "Moves a game and leaves a folder link behind, so its launcher still finds it."}}
def migrate():
    """Moves a library from the old maio_ names. The old data file is also kept as a backup."""
    old_lib, old_data = HOME / "maio_library", HOME / "maio_data.json"
    if old_lib.is_dir():
        if not LIB.exists(): os.replace(old_lib, LIB)
        else:
            for x in old_lib.iterdir():
                if not (LIB / x.name).exists(): os.replace(x, LIB / x.name)
    if old_data.is_file() and not DATA.exists():
        LIB.mkdir(exist_ok=True)
        shutil.copy2(old_data, HOME / "maio_data.backup.json")
        os.replace(old_data, DATA)
    for icon in (ICON_PNG, ICON_ICO):  # up to v0.0.313 these sat beside the program
        if (HOME / icon.name).is_file() and not icon.exists():
            ICON_DIR.mkdir(parents=True, exist_ok=True)
            os.replace(HOME / icon.name, icon)

migrate()
db = json.loads(DATA.read_text("utf-8")) if DATA.exists() else {"settings": {}, "games": []}

SECTIONS = {"drives": ("drive", "letter"), "launchers": ("launcher", "id"), "presets": ("preset", None)}

def ini_parser():
    p = configparser.ConfigParser(interpolation=None)
    p.optionxform = str
    return p

def write_ini(s):
    p = ini_parser()
    p["appearance"] = {k: str(v) for k, v in s.items() if k not in SECTIONS}
    for name, (prefix, key) in SECTIONS.items():
        items = s.get(name) or ({} if key is None else [])
        if isinstance(items, str): continue  # very old format, the page converts it
        pairs = items.items() if key is None else [(x[key], x) for x in items]
        for label, x in pairs: p[f"{prefix}.{label}"] = {k: str(v) for k, v in x.items() if k != key}
    text = io.StringIO()
    p.write(text)
    INI.write_text("; Edit while mgl is closed.\n" + text.getvalue(), "utf-8")

def read_ini():
    p = ini_parser()
    p.read_string(INI.read_text("utf-8-sig"))
    s = dict(p["appearance"]) if "appearance" in p else {}
    for name, (prefix, key) in SECTIONS.items():
        found = [(h.split(".", 1)[1], dict(p[h])) for h in p.sections() if h.startswith(prefix + ".")]
        if found: s[name] = dict(found) if key is None else [{key: label, **x} for label, x in found]
    return s

if INI.exists():
    try: db["settings"] = read_ini()
    except (configparser.Error, UnicodeError): os.replace(INI, HOME / "settings.bad.ini")  # kept so you can fix it

KEYS, KEY_NAMES = MODULE_DIR / "api_library.json", ("rawg", "sgdb")

def write_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2), "utf-8")
    os.replace(tmp, path)

if (LIB / "api_library.json").is_file() and not KEYS.exists():  # where v0.0.266 kept it
    MODULE_DIR.mkdir(exist_ok=True)
    os.replace(LIB / "api_library.json", KEYS)

for x in db.get("games", []):  # up to v0.0.318 this was spelled "EA app"
    if x.get("service") == "EA app": x["service"] = "EA App"
for x in db.get("settings", {}).get("launchers") or []:
    if isinstance(x, dict) and x.get("name") == "EA app": x["name"] = "EA App"

if KEYS.exists():
    try: db.update({k: v for k, v in json.loads(KEYS.read_text("utf-8-sig")).items() if k in KEY_NAMES})
    except (ValueError, AttributeError): os.replace(KEYS, MODULE_DIR / "api_library.bad.json")  # kept so you can fix it

TEXTS = HOME / "text.json"  # wording changed in DEV mode: {"original": "replacement"}

def texts(new=None):
    with LOCK:
        if new is not None: write_json(TEXTS, new)
        if not TEXTS.exists(): return {}
        try: return dict(json.loads(TEXTS.read_text("utf-8-sig")))
        except (ValueError, TypeError):
            os.replace(TEXTS, HOME / "text.bad.json")  # kept so you can fix it
            return {}

def folder_for(g):
    """"007 First Light" (2026) -> 007firstlight_2026, unless you named the folder yourself"""
    if g.get("asset_name"): return g["asset_name"]
    name = re.sub(r"[\W_]+", "", g["name"].lower())[:60] or g["id"]
    if re.fullmatch(r"con|prn|aux|nul|com\d|lpt\d", name): name += "game"  # Windows won't allow these
    dates = [r.get("date", "") for r in g.get("releases") or []] or [g.get("released", "")]
    years = [m[0] for d in dates if (m := re.search(r"(19|20)\d\d", d or ""))]
    return name + ("_" + min(years) if years else "")

def gdir(gid):
    g = next((g for g in db["games"] if g["id"] == gid), {})
    return LIB / (g.get("dir") or gid)

def name_folders():
    taken = {"fonts"}  # reserved for installed fonts
    named = {g["asset_name"].lower(): g["id"] for g in db["games"] if g.get("asset_name")}
    for g in db["games"]:
        now, base = g.get("dir") or g["id"], folder_for(g)
        want, n = base, 2
        while want.lower() in taken or named.get(want.lower(), g["id"]) != g["id"] or (want != now and (LIB / want).exists()): want, n = f"{base}_{n}", n + 1
        if want != now and (LIB / now).is_dir():
            try: os.replace(LIB / now, LIB / want)
            except OSError: want = now  # a file is open; renamed at a later save
        g["dir"] = want
        taken.add(want.lower())

SERVICES = {"Steam": (["steam.exe"], ["Steam"]),
    "Epic Games": (["EpicGamesLauncher.exe"], ["Epic Games/Launcher/Portal/Binaries/Win64", "Epic Games/Launcher/Portal/Binaries/Win32"]),
    "GOG Galaxy": (["GalaxyClient.exe"], ["GOG Galaxy"]),
    "Ubisoft Connect": (["UbisoftConnect.exe", "upc.exe"], ["Ubisoft/Ubisoft Game Launcher"]),
    "EA App": (["EADesktop.exe", "EALauncher.exe"], ["Electronic Arts/EA Desktop/EA Desktop"]),
    "Battle.net": (["Battle.net Launcher.exe", "Battle.net.exe"], ["Battle.net"]),
    "RecompLauncher": (["RecompLauncher.exe"], ["RecompLauncher"])}

def registry_paths(name, exes):
    if os.name != "nt": return
    import winreg
    def value(hive, key, item):
        try:
            with winreg.OpenKey(hive, key) as k: return str(winreg.QueryValueEx(k, item)[0]).strip('"')
        except OSError: return ""
    if name == "Steam": yield value(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamExe")
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for exe in exes: yield value(hive, base + "\\App Paths\\" + exe, "")
        for root in (base, base.replace("SOFTWARE", r"SOFTWARE\WOW6432Node")):
            root += r"\Uninstall"
            try:
                with winreg.OpenKey(hive, root) as k: subs = [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
            except OSError: continue
            for sub in subs:
                if name.lower() not in value(hive, root + "\\" + sub, "DisplayName").lower(): continue
                folder = value(hive, root + "\\" + sub, "InstallLocation")
                icon = value(hive, root + "\\" + sub, "DisplayIcon").split(",")[0].strip('"')
                if folder: yield from (os.path.join(folder, exe) for exe in exes)
                yield icon

def locate(name):
    """Looks for a service's program in the registry and the usual folders."""
    name = name.strip()
    if not name: raise ValueError("Enter the service's name first.")
    exes, subs = SERVICES.get(name, ([name + ".exe"], [name]))
    wanted = {e.lower() for e in exes}
    for p in registry_paths(name, exes):
        if p and Path(p).name.lower() in wanted and os.path.isfile(p): return {"path": str(Path(p))}
    bases = [Path(os.environ[v]) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA") if os.environ.get(v)]
    for d in "CDEFGH":
        root = Path(d + ":/")
        if os.name == "nt" and root.is_dir(): bases += [root, root / "Games", root / "Program Files (x86)", root / "Program Files"]
    for base in bases:
        for sub in [*subs, "Programs/" + subs[0]]:
            for exe in exes:
                if (base / sub / exe).is_file(): return {"path": str(base / sub / exe)}
    return {"path": ""}

def save():
    with LOCK:
        name_folders()
        LIB.mkdir(exist_ok=True)
        MODULE_DIR.mkdir(exist_ok=True)
        write_json(KEYS, {k: db[k] for k in KEY_NAMES if db.get(k)})  # first, so a key is never only in memory
        write_json(DATA, {k: v for k, v in db.items() if k not in KEY_NAMES})
        write_ini(db["settings"])

def find(gid):
    for g in db["games"]:
        if g["id"] == gid: return g
    raise ValueError("Game not found.")

def pick_shortcut():
    # Windows' own dialog, told to return the shortcut itself rather than its target
    script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
              "Add-Type -AssemblyName System.Windows.Forms;"
              "$d=New-Object System.Windows.Forms.OpenFileDialog;$d.DereferenceLinks=$false;"
              "$d.Filter='Shortcuts (*.lnk;*.url)|*.lnk;*.url|All files (*.*)|*.*';"
              "$o=New-Object System.Windows.Forms.Form;$o.TopMost=$true;"
              "if($d.ShowDialog($o) -eq 'OK'){$d.FileName}")
    out = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", script], capture_output=True,
                         text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW)
    if out.returncode: raise ValueError("Couldn't open the file dialog. Paste the path instead.")
    return {"path": out.stdout.strip()}

def pick(kind):
    if kind == "shortcut" and os.name == "nt": return pick_shortcut()
    if PICKER: return {"path": PICKER(kind)}
    code = """
import sys, tkinter as tk
from tkinter import filedialog as f
r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True)
k = sys.argv[1]
types = {'shortcut': [('Shortcuts', '*.lnk *.url *.desktop'), ('All', '*.*')],
         'exe': [('Programs', '*.exe *.bat *.lnk'), ('All', '*.*')],
         'manual': [('Manuals', '*.pdf *.epub *.mobi *.azw3 *.djvu *.cbz *.cbr *.txt *.md *.rtf *.doc *.docx *.odt *.png *.jpg *.jpeg *.webp'), ('All', '*.*')],
         'zip': [('Zip files', '*.zip')],
         'module': [('Programs', '*.exe'), ('All', '*.*')],
         'engine': [('Python', '*.py'), ('All', '*.*')],
         'web': [('Web page', '*.html'), ('All', '*.*')],
         'image': [('Images', '*.png *.jpg *.jpeg *.webp *.gif *.ico *.bmp')]}
p = f.askdirectory() if k == 'folder' else f.askopenfilename(filetypes=types[k])
print(p or '')
"""
    out = subprocess.run([sys.executable, "-c", code, kind], capture_output=True, text=True,
                         encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if out.returncode: raise ValueError("Couldn't open the file dialog. Paste the path instead.")
    return {"path": out.stdout.strip()}

# folder names that say which service a game came from, compared without spaces or punctuation
SERVICE_FOLDERS = {"Local": ("local",), "Steam": ("steam", "steamapps", "steamlibrary"), "Epic": ("epic", "epicgames"),
    "GOG": ("gog", "goggames", "goggalaxy"), "Uplay": ("uplay", "ubisoft", "ubisoftconnect", "ubisoftgamelauncher"),
    "EA App": ("ea", "eaapp", "eagames", "electronicarts", "origin", "origingames"),
    "Battle.net": ("battlenet",), "RecompLauncher": ("recomp", "recomplauncher")}

def folder_service(folder):
    """The service named by a folder above the game, the nearest one first, or "" if none is."""
    plain = lambda s: "".join(c for c in s.lower() if c.isalnum())
    names = {alias: service for service, aliases in SERVICE_FOLDERS.items() for alias in aliases}
    for l in db["settings"].get("launchers", []):  # services you added yourself
        name = l.get("name", "").strip()
        if plain(name): names.setdefault(plain(name), name)
    return next((names[plain(p)] for p in reversed(Path(folder).parts[:-1]) if plain(p) in names), "")

def detect_services():
    """Once, for games added before mgl read the service from the folder."""
    if db.get("services_detected"): return
    for g in db["games"]:
        found = folder_service(g["folder"]) or folder_service(g.get("link", ""))
        if found: g["service"] = found
        elif not g.get("service") and (g.get("match") or {}).get("source") == "Steam": g["service"] = "Steam"
    db["services_detected"] = True

def save_game(d):
    with LOCK:
        gid = d.get("id") or uuid.uuid4().hex[:10]
        if gid in MOVING: raise ValueError("This game is being moved.")
        old = find(gid) if d.get("id") else {"art": {}}
        folder = Path(d["folder"].strip().strip('"')).resolve()
        if not d["folder"].strip() or not folder.is_dir(): raise ValueError("Directory not found.")
        exe = Path(d["exe"].strip().strip('"'))
        exe = (exe if exe.is_absolute() else folder / exe).resolve()
        if not exe.is_file() or folder not in exe.parents:
            raise ValueError("The executable must be a file inside the game's directory.")
        launcher = d.get("launcher", old.get("launcher", "")).strip().strip('"')
        if launcher:
            lp = (folder / launcher).resolve()  # an absolute path replaces the folder
            if not lp.is_file(): raise ValueError("Launcher file not found.")
            launcher = str(lp.relative_to(folder)) if folder in lp.parents else str(lp)
        command = d.get("service_cmd", old.get("service_cmd", "")).strip()
        mode = old.get("launch_mode", "direct")
        if command and not old.get("service_cmd"): mode = "service"
        elif launcher and not old.get("launcher") and mode != "service": mode = "launcher"
        if (mode == "service" and not command) or (mode == "launcher" and not launcher): mode = "direct"
        art = {}
        for slot, src in d.get("art", {}).items():
            if slot not in SLOTS or not src: continue
            if src == old["art"].get(slot): art[slot] = src; continue
            if slot == "manual" and is_url(src.strip()): art[slot] = src.strip(); continue  # downloaded only when asked
            if slot == "manual":  # used where it is until you choose Install
                p = Path(src.strip().strip('"'))
                if not p.is_file() or p.suffix.lower() not in MANUALS: raise ValueError("manual: choose a valid document or link.")
                p = p.resolve()
                art[slot] = p.name if p.parent == gdir(gid).resolve() else str(p)
                continue
            src = Path(src.strip().strip('"'))
            if not src.is_file() or src.suffix.lower() not in IMG: raise ValueError(f"{slot}: choose a valid image.")
            art[slot] = str(src.resolve())  # used where it is, never copied
        for slot, name in old["art"].items():
            if art.get(slot) != name and not is_url(name) and not Path(name).is_absolute():  # only old copies made by mgl
                (gdir(gid) / name).unlink(missing_ok=True)
        game = {"id": gid, "name": d.get("name", "").strip() or folder.name,
                "folder": str(folder), "exe": str(exe.relative_to(folder)), "art": art,
                **{k: old[k] for k in META if k in old},
                "launcher": launcher, "service_cmd": command, "launch_mode": mode}
        if old.get("folder") != game["folder"]:  # new game or new directory
            found = folder_service(game["folder"])
            if found: game["service"] = found
        if not d.get("id"): add_steam_link(game)
        elif old.get("folder") != game["folder"]:  # pointed somewhere else by hand
            game.pop("steam_managed", None); game.pop("steam_missing", None)
        typed = Path(d["folder"].strip().strip('"'))
        if is_link(typed): game["link"] = os.path.abspath(typed)
        elif old.get("folder") != game["folder"]: game.pop("link", None)
        if d.get("id"): db["games"][db["games"].index(old)] = game
        else: db["games"].append(game)
        if not d.get("id") or (old.get("folder"), old.get("exe")) != (game["folder"], game["exe"]):
            if art.get("icon", "exe_icon_").startswith("exe_icon_"):
                try: exe_icon(game)
                except OSError: pass
            game["icon_checked"] = True
        save()
        return game

def info(gid):
    folder = Path(find(gid)["folder"])
    if not folder.is_dir(): return {"missing": True}
    total = 0
    for base, _, files in os.walk(folder):
        for f in files:
            try: total += os.lstat(os.path.join(base, f)).st_size
            except OSError: pass
    return {"size": total, "drive": folder.drive or "/", "free": shutil.disk_usage(folder).free}

def file_version(path):
    """The version number Windows shows under a file's properties, or "" if it has none."""
    if os.name != "nt": return ""
    import ctypes
    from ctypes import wintypes as w
    v = ctypes.WinDLL("version")
    v.GetFileVersionInfoSizeW.argtypes = [w.LPCWSTR, ctypes.POINTER(w.DWORD)]
    v.GetFileVersionInfoW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p]
    v.VerQueryValueW.argtypes = [ctypes.c_void_p, w.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(w.UINT)]
    size = v.GetFileVersionInfoSizeW(path, None)
    if not size: return ""
    buf, at, length = ctypes.create_string_buffer(size), ctypes.c_void_p(), w.UINT()
    if not v.GetFileVersionInfoW(path, 0, size, buf): return ""
    if not v.VerQueryValueW(buf, "\\", ctypes.byref(at), ctypes.byref(length)) or length.value < 52: return ""
    fixed = (w.DWORD * 4).from_address(at.value)
    high, low = fixed[2], fixed[3]
    return f"{high >> 16}.{high & 0xFFFF}.{low >> 16}.{low & 0xFFFF}"

def disks(d):
    out = {}
    for c in d["letters"]:
        try:
            u = shutil.disk_usage(c[:1] + ":\\"); out[c] = {"total": u.total, "used": u.used}
        except OSError: pass
    return out

def open_folder(gid):
    folder = find(gid)["folder"]
    if not os.path.isdir(folder): raise ValueError("Directory not found.")
    if os.name == "nt": os.startfile(folder)
    else: webbrowser.open(Path(folder).as_uri())
    return {}

def guess_exe(folder):
    root = Path(folder.strip().strip('"'))
    if not folder.strip() or not root.is_dir(): return {"exe": ""}
    plain = lambda s: "".join(c for c in s.lower() if c.isalnum())
    name, found = plain(root.name), []
    for base, dirs, files in os.walk(root):
        depth = len(Path(base).relative_to(root).parts)
        if depth >= 3: dirs[:] = []
        for f in files:
            p = Path(base) / f; n = plain(p.stem)
            if p.suffix.lower() != ".exe" or any(x in n for x in ("unins", "setup", "redist", "crash", "vcredist", "dxsetup", "dotnet")): continue
            try: found.append(((n != name, not (n and (n in name or name in n)), depth, -p.stat().st_size), str(p)))
            except OSError: pass
    return {"exe": min(found)[1] if found else ""}

def batch_scan(folder):
    """One entry for each new subfolder that has a program in it."""
    root = Path(folder.strip().strip('"'))
    if not folder.strip() or not root.is_dir(): raise ValueError("Directory not found.")
    for sub in ("steamapps/common", "common"):  # a Steam library picked higher up
        if (root / sub).is_dir(): root = root / sub; break
    have = {os.path.normcase(g["folder"]) for g in db["games"]}
    found = []
    for d in sorted((d for d in root.iterdir() if d.is_dir()), key=lambda d: d.name.lower()):
        if os.path.normcase(str(d.resolve())) in have or d.name == "Steamworks Shared": continue
        exe = guess_exe(str(d))["exe"]
        if exe: found.append({"name": steam_app(str(d)).get("name") or d.name, "folder": str(d), "exe": exe})
    return found

def window_title():
    web = sys.modules.get("webview")  # only there when running as the app
    if PICKER and web and web.windows: web.windows[0].set_title(f"modular game launcher | {VERSION}")
    apply_icon()
    return {}

def own_windows(hidden=False):
    """Handles of the app window (Windows app only)."""
    if os.name != "nt" or not PICKER: return []
    import ctypes
    from ctypes import wintypes as w
    u = ctypes.WinDLL("user32")
    u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    u.IsWindowVisible.argtypes = [w.HWND]
    proc = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    found = []
    def each(hwnd, _):
        pid, title = w.DWORD(), ctypes.create_unicode_buffer(256)
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == os.getpid() and (hidden or u.IsWindowVisible(hwnd)):
            u.GetWindowTextW(hwnd, title, 256)
            if title.value.startswith("modular game launcher"): found.append(hwnd)
        return True
    u.EnumWindows.argtypes = [proc, w.LPARAM]
    u.EnumWindows(proc(each), 0)
    return found

def title_bar(bg, text):
    """Colors the title bar to match the theme. Windows 11 takes the colors; Windows 10 only light or dark."""
    if not all(re.fullmatch(r"#[0-9a-fA-F]{6}", c or "") for c in (bg, text)): return {}
    windows = own_windows()
    if not windows: return {}
    import ctypes
    from ctypes import wintypes as w
    dwm, u = ctypes.WinDLL("dwmapi"), ctypes.WinDLL("user32")
    dwm.DwmSetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
    u.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
    r, g, b = bytes.fromhex(bg[1:])
    dark = int(r * .3 + g * .6 + b * .1 <= 140)
    ref = lambda c: int(c[5:7] + c[3:5] + c[1:3], 16)  # Windows wants blue, green, red
    for hwnd in windows:
        def put(attribute, value):
            v = w.DWORD(value)
            return dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(v), ctypes.sizeof(v))
        if put(20, dark): put(19, dark)  # dark title bar; 19 on older Windows 10
        put(35, ref(bg))    # title bar
        put(36, ref(text))  # title text
        u.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x37)  # redraw the frame in place
    return {}

OLD_ICONS = {}  # the window's own icons, so "default" can put them back

LOADED_ICONS, ICON_LOCK, ICON_KEEPER = {}, threading.Lock(), []

def apply_icon():
    """Puts your icon on the app window and its taskbar button, and keeps it there (Windows app only)."""
    if os.name != "nt" or not PICKER: return
    put_icon()
    if not ICON_KEEPER:
        ICON_KEEPER.append(threading.Thread(target=keep_icon, daemon=True))
        ICON_KEEPER[0].start()

def keep_icon():
    """The window can put its own icon back, for example after being hidden or recreated, so check regularly."""
    while True:
        time.sleep(2)
        try: put_icon()
        except OSError: pass

def put_icon():
    import ctypes
    from ctypes import wintypes as w
    u = ctypes.WinDLL("user32")
    u.LoadImageW.restype, u.LoadImageW.argtypes = w.HANDLE, [w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT]
    u.SendMessageW.restype, u.SendMessageW.argtypes = ctypes.c_ssize_t, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    with ICON_LOCK:
        stamp = icon_stamp()
        for hwnd in own_windows(hidden=True):
            for which, size in ((0, u.GetSystemMetrics(49)), (1, u.GetSystemMetrics(11))):  # small, big
                key = (hwnd, which)
                if ICON_ICO.is_file():
                    loaded = (stamp, size)
                    if loaded not in LOADED_ICONS:
                        LOADED_ICONS[loaded] = u.LoadImageW(None, str(ICON_ICO), 1, size, size, 0x10)  # from file
                    icon, now = LOADED_ICONS[loaded], u.SendMessageW(hwnd, 0x7F, which, 0)
                    if not icon or now == icon: continue
                    if key not in OLD_ICONS: OLD_ICONS[key] = now
                    u.SendMessageW(hwnd, 0x80, which, icon)
                elif key in OLD_ICONS:
                    u.SendMessageW(hwnd, 0x80, which, OLD_ICONS.pop(key))

def set_icon(images, original=None):
    """images: square PNGs made by the page, smallest first. None at all goes back to the default."""
    head = "data:image/png;base64,"
    if not images:
        for f in (ICON_PNG, ICON_ICO, *ICON_DIR.glob("app_icon_original.*")): f.unlink(missing_ok=True)
    else:
        pngs = []
        for x in images:
            data = base64.b64decode(x["data"][len(head):]) if x["data"].startswith(head) else b""
            size = int(x["size"])
            if not data.startswith(b"\x89PNG") or not 0 < size <= 256: raise ValueError("That icon couldn't be saved.")
            pngs.append((size, data))
        entries, at = b"", 6 + 16 * len(pngs)
        for size, data in pngs:  # an .ico file is a small index followed by the images
            entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), at)
            at += len(data)
        ICON_DIR.mkdir(parents=True, exist_ok=True)
        ICON_ICO.write_bytes(struct.pack("<HHH", 0, 1, len(pngs)) + entries + b"".join(d for _, d in pngs))
        ICON_PNG.write_bytes(pngs[-1][1])
        ext = Path(original["name"]).suffix.lower() if original else ""
        if ext in IMG:  # your file as it was, so mgl never depends on where it came from
            data = base64.b64decode(original["data"])
            for old in ICON_DIR.glob("app_icon_original.*"): old.unlink(missing_ok=True)
            (ICON_DIR / ("app_icon_original" + ext)).write_bytes(data)
    apply_icon()
    return {"app_icon": icon_stamp()}

def icon_stamp():
    return ICON_PNG.stat().st_mtime_ns // 1000000 if ICON_PNG.is_file() else 0

def tree_size(path):
    """Bytes under a folder. Folder links are skipped, so linked games aren't counted."""
    total = 0
    for base, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if not is_link(os.path.join(base, d))]
        for f in files:
            try: total += os.lstat(os.path.join(base, f)).st_size
            except OSError: pass
    return total

def backup_folders():
    """Only the folders mgl itself makes when updating, such as v0.0.311 or v0.0.311_20260101-120000."""
    if not BACKUPS.is_dir() or is_link(BACKUPS): return []
    return [x for x in BACKUPS.iterdir() if x.is_dir() and not is_link(x) and re.fullmatch(r"v\d+\.\d+\.\d+(_\d{8}-\d{6})?", x.name)]

def usage():
    old = backup_folders()
    return {"total": tree_size(HOME), "assets": tree_size(LIB), "backups": sum(map(tree_size, old)), "count": len(old),
            "folder": str(HOME), "assets_folder": str(LIB)}

def clear_backups():
    if MOVING: raise ValueError("A game is moving. Try again after it finishes.")
    try:
        for x in backup_folders(): remove_tree(x)
        if BACKUPS.is_dir() and not any(BACKUPS.iterdir()): BACKUPS.rmdir()
    except OSError as e: raise ValueError(f"Some backups couldn't be deleted. ({e})")
    return usage()

def clear_assets():
    """Empties the assets folder. The library file stays, as do art files kept elsewhere."""
    with LOCK:
        if MOVING: raise ValueError("A game is moving. Try again after it finishes.")
        root = LIB.resolve()
        def inside(v):  # relative names are copies kept in the assets folder
            return bool(v) and not is_url(v) and (not Path(v).is_absolute() or root in Path(v).resolve().parents)
        for g in db["games"]:
            for t in g.get("tools", []):  # buttons go back to where their file came from
                v = t.get("target", "")
                if v and Path(v).name == v and (gdir(g["id"]) / v).is_file(): t["target"] = t.pop("source", "")
            art, crop = g.get("art", {}), g.get("logo_crop") or {}
            if crop and inside(crop.get("to")):
                if art.get("logo") == crop["to"] and not inside(crop.get("from")): art["logo"] = crop["from"]
                g.pop("logo_crop", None)
            g["art"] = {k: v for k, v in art.items() if not inside(v)}
            g.pop("icon_checked", None)  # exe icons come back at the next start
        save()  # first, so the library never points at files that are gone
        failed = []
        for x in LIB.iterdir():
            if x in (DATA, DATA.with_suffix(".tmp"), ICON_DIR, FONT_DIR): continue
            try:
                if is_link(x): drop_link(x)
                elif x.is_dir(): remove_tree(x)
                else: x.unlink()
            except OSError: failed.append(x.name)
    if failed: raise ValueError("Some files are in use and weren't deleted: " + ", ".join(failed[:5]))
    return usage()

def rename_assets(gid, name):
    """Renames a game's folder inside assets. An empty name goes back to the automatic one."""
    with LOCK:
        if gid in MOVING: raise ValueError("This game is being moved.")
        g, name = find(gid), name.strip()
        old = g.get("dir") or gid
        if name:
            if (len(name) > 80 or name.endswith(".") or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
                    or re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name, re.I)
                    or name.lower() in (DATA.name.lower(), DATA.with_suffix(".tmp").name.lower(), ICON_DIR.name)):
                raise ValueError('That folder name isn\'t allowed. Avoid < > : " / \\ | ? * and a dot at the end.')
            if any(o is not g and name.lower() in ((o.get("dir") or o["id"]).lower(), o.get("asset_name", "").lower()) for o in db["games"]):
                raise ValueError("Another game already uses that folder name.")
            now, new = LIB / old, LIB / name
            if new.exists() and not (now.exists() and os.path.samefile(now, new)):
                raise ValueError("The assets folder already has something with that name.")
            if now.is_dir() and old != name:
                try: os.replace(now, new)
                except OSError: raise ValueError("Couldn't rename the folder. Close any file open from it and try again.")
            g["dir"] = g["asset_name"] = name
        else:
            g.pop("asset_name", None)
            name_folders()
        repoint(LIB / old, LIB / g["dir"])
        save()
        return {"dir": g["dir"]}

def repoint(old, new):
    """Fixes full paths that point into a renamed assets folder."""
    def moved(v):
        p = Path(v)
        return str(new / p.relative_to(old)) if p.is_absolute() and old in p.parents else v
    for g in db["games"]:
        g["art"] = {k: v if is_url(v) else moved(v) for k, v in g.get("art", {}).items()}
        if g.get("logo_crop"): g["logo_crop"] = {k: moved(v) for k, v in g["logo_crop"].items()}

def details(gid):
    g = find(gid)
    exe = Path(g["folder"]) / g["exe"]
    try: modified = exe.stat().st_mtime
    except OSError: return {"version": "", "modified": 0, "link": ""}
    st = exe.stat()
    created = getattr(st, "st_birthtime", st.st_ctime)
    return {"version": file_version(str(exe)), "modified": modified, "created": created, "link": move_info(gid)["link"]}

def process_paths():
    """Full exe path of every process Windows lets us see."""
    import ctypes
    from ctypes import wintypes as w
    k, ps = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
    k.OpenProcess.restype, k.OpenProcess.argtypes = w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]
    k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    k.CloseHandle.argtypes = [w.HANDLE]
    pids, used = (w.DWORD * 16384)(), w.DWORD()
    ps.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(used))
    paths = []
    for pid in pids[:used.value // ctypes.sizeof(w.DWORD)]:
        h = k.OpenProcess(0x1000, False, pid)  # query limited information
        if not h: continue
        buf, size = ctypes.create_unicode_buffer(32768), w.DWORD(32768)
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)): paths.append(os.path.normcase(buf.value))
        k.CloseHandle(h)
    return paths

def offline_games():
    """{game id: drive} for games whose drive isn't connected."""
    seen, out = {}, {}
    for g in list(db["games"]):
        a = Path(g["folder"]).anchor
        if a not in seen: seen[a] = os.path.isdir(a)
        if not seen[a]: out[g["id"]] = a[:2].upper()
    return out

def keep_file(gid, src, prefix, types=MANUALS):
    """Puts a copy of a document in the game's assets folder. A link to anything else stays a link."""
    folder = gdir(gid)
    online = bool(as_link(src))
    if online:
        try:
            with urlopen(Request(as_link(src), headers={"User-Agent": "Mozilla/5.0 mgl"}), timeout=30) as r:
                kind, final = r.headers.get_content_type(), urlparse(r.geturl()).path
                if kind == "text/html": return src
                named = r.headers.get_filename() or unquote(Path(final).name)
                data = r.read(300_000_001)
        except (OSError, ValueError): raise ValueError("Couldn't download that file. Check the link.")
        if len(data) > 300_000_000: raise ValueError("That file is over 300 MB.")
        ext = ".pdf" if data.startswith(b"%PDF") else Path(named).suffix.lower()
        if ext not in types: return src
    else:
        path = Path(src)
        if not path.is_file() or path.suffix.lower() not in types: raise ValueError("File not found, or it isn't a document.")
        named, ext = path.name, path.suffix.lower()
        if path.resolve().parent == folder.resolve(): return path.name
    stem = re.sub(r"[^\w .()-]+", "_", Path(named).stem)[:60].strip(" .") or "file"
    base = stem if stem.startswith(prefix) else f"{prefix}_{stem}"
    name, n = base + ext, 2
    if prefix != "manual":  # two buttons may have different files with the same name
        fresh = data if online else path.read_bytes()
        while (folder / name).is_file() and (folder / name).read_bytes() != fresh: name, n = f"{base}_{n}{ext}", n + 1
    folder.mkdir(parents=True, exist_ok=True)
    if online: (folder / name).write_bytes(data)
    else: shutil.copyfile(path, folder / name)
    return name

def manual_download(gid):
    """Downloads a linked manual, or copies one from elsewhere on this PC."""
    g = find(gid)
    source = g["art"].get("manual", "")
    if not is_url(source) and not Path(source).is_absolute(): raise ValueError("The manual is already in the assets folder.")
    name = keep_file(gid, source, "manual")  # outside the lock: a download can take a while
    if name == source: return {"saved": False}
    with LOCK:
        g = find(gid)
        if gid in MOVING or g["art"].get("manual") != source: raise ValueError("The game changed during the download. Try again.")
        g["art"]["manual"] = name
        save()
    return {"saved": True}

def tool_file(gid, tid):
    """Copies a custom button's PDF link or local document into the assets folder and points the button at it."""
    def tool():
        t = next((t for t in find(gid).get("tools", []) if t["id"] == tid), None)
        if not t: raise ValueError("That button no longer exists.")
        return t
    raw = tool().get("target", "")
    source = raw.strip().strip('"')
    online = bool(as_link(source))
    if not online and not Path(source).is_absolute(): raise ValueError("Enter a PDF link or a document's full path.")
    name = keep_file(gid, source, "button", (".pdf",) if online else MANUALS)
    if name == source: raise ValueError("That link isn't a downloadable PDF, so it was kept as a link.")
    with LOCK:
        t = tool()
        if gid in MOVING or t.get("target", "") != raw: raise ValueError("The button changed during the download. Try again.")
        t["source"], t["target"] = source, name  # the source comes back if the assets folder is cleared
        save()
    return {"saved": True}

FONT_DIR = LIB / "fonts"
FONT_TYPES = {".ttf": "font/ttf", ".otf": "font/otf", ".woff": "font/woff", ".woff2": "font/woff2"}

WEIGHTS = (("hairline", 100), ("thin", 100), ("extralight", 200), ("ultralight", 200), ("semibold", 600), ("demibold", 600),
           ("extrabold", 800), ("ultrabold", 800), ("light", 300), ("medium", 500), ("bold", 700), ("black", 900), ("heavy", 900))
STRETCH = (50, 62.5, 75, 87.5, 100, 112.5, 125, 150, 200)

def font_ext(data):
    return {b"OTTO": ".otf", b"wOFF": ".woff", b"wOF2": ".woff2", b"true": ".ttf", b"\0\1\0\0": ".ttf"}.get(data[:4])

def clean_name(text):
    return re.sub(r"[^\w ()-]+", " ", text).strip()[:60].strip()

def font_tables(data):
    """The tables that describe a font. WOFF2 is compressed in a way Python can't read, so it gives none."""
    found, woff = {}, data[:4] == b"wOFF"
    if data[:4] == b"wOF2": return found
    for i in range(struct.unpack_from(">H", data, 12 if woff else 4)[0]):
        if woff:
            tag, at, packed, size = struct.unpack_from(">4sIII", data, 44 + 20 * i)
        else:
            tag, _, at, size = struct.unpack_from(">4sIII", data, 12 + 16 * i)
            packed = size
        if tag in (b"OS/2", b"name", b"fvar"):
            raw = data[at:at + packed]
            found[tag] = zlib.decompress(raw) if packed < size else raw
    return found

def font_face(data, filename):
    """(family, weight, style, stretch) read from the font itself, or guessed from its file name."""
    stem = Path(filename).stem
    plain = re.sub(r"[^a-z]", "", stem.lower())
    family = re.split(r"[-_\[]", stem)[0]
    weight = str(next((n for word, n in WEIGHTS if word in plain), 400))
    style = "italic" if "italic" in plain or "oblique" in plain else "normal"
    stretch = "100%"
    try:
        tables = font_tables(data)
        if b"OS/2" in tables:
            heavy, wide = struct.unpack_from(">HH", tables[b"OS/2"], 4)
            if 1 <= heavy <= 1000: weight = str(heavy)
            if 1 <= wide <= 9: stretch = f"{STRETCH[wide - 1]}%"
            style = "italic" if struct.unpack_from(">H", tables[b"OS/2"], 62)[0] & 0x201 else "normal"
        if b"name" in tables:
            table, names = tables[b"name"], {}
            _, count, base = struct.unpack_from(">HHH", table, 0)
            for i in range(count):
                platform, _, language, key, size, at = struct.unpack_from(">6H", table, 6 + 12 * i)
                if platform == 3 and key in (1, 16) and (key not in names or language == 0x409):
                    names[key] = table[base + at:base + at + size].decode("utf-16-be", "ignore")
            family = names.get(16) or names.get(1) or family
        if b"fvar" in tables:  # a variable font holds a whole range in one file
            table = tables[b"fvar"]
            start, _, count, size = struct.unpack_from(">HHHH", table, 4)
            for i in range(count):
                tag, low, _, high = struct.unpack_from(">4siii", table, start + size * i)
                low, high = low / 65536, high / 65536
                if tag == b"wght": weight = f"{low:g} {high:g}"
                if tag == b"wdth": stretch = f"{low:g}% {high:g}%"
    except (struct.error, zlib.error, ValueError): pass
    family = clean_name(re.sub(r"\s*\d+pt\b", "", family)) or "font"  # optical sizes belong to one family
    return family, weight, style, stretch

def font_faces():
    """Every installed font, with the files that make up each one."""
    found = {}
    if not FONT_DIR.is_dir(): return found
    for f in sorted(FONT_DIR.iterdir()):
        if f.suffix.lower() in FONT_TYPES and f.is_file(): found[f.name] = [{"file": f.name}]
        elif (f / "faces.json").is_file():
            try: found[f.name] = json.loads((f / "faces.json").read_text("utf-8"))
            except (OSError, ValueError): pass
    return found

def font_state():
    faces = font_faces()
    return {"fonts": list(faces), "faces": faces}

def install_family(family, files):
    """Saves one family's files together. files is a list of (data, weight, style, stretch)."""
    span = lambda text: [float(n.rstrip("%")) for n in text.split()]
    variable = [(style, span(stretch)) for _, weight, style, stretch in files if " " in weight]
    keep = {}
    for data, weight, style, stretch in files:
        if " " not in weight and any(s == style and r[0] <= span(stretch)[0] <= r[-1] for s, r in variable):
            continue  # the variable file already covers this one
        keep.setdefault((weight, style, stretch), data)
    folder = FONT_DIR / family
    if folder.is_dir(): shutil.rmtree(folder)
    folder.mkdir(parents=True)
    faces = []
    for n, ((weight, style, stretch), data) in enumerate(keep.items()):
        name = f"{n}{font_ext(data)}"
        (folder / name).write_bytes(data)
        faces.append({"file": f"{family}/{name}", "weight": weight, "style": style, "stretch": stretch})
    write_json(folder / "faces.json", faces)

def font_pack(items):
    """Installs the fonts from a zip or folder, one entry per family. items gives (file name, size, reader)."""
    families, count, total = {}, 0, 0
    for name, size, read in items:
        base = Path(name).name
        if base.startswith("._") or Path(base).suffix.lower() not in FONT_TYPES or size > 30_000_000: continue
        count, total = count + 1, total + size
        if count > 500 or total > 200_000_000: raise ValueError("That has too many fonts. Choose one font's folder or zip.")
        data = read()
        if not font_ext(data): continue
        family, *face = font_face(data, base)
        families.setdefault(family, []).append((data, *face))
    if not families: raise ValueError("No TTF, OTF, WOFF or WOFF2 fonts were found there.")
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    for family, files in families.items(): install_family(family, files)
    main = max(families, key=lambda f: len(families[f]))
    return {"name": main, "added": list(families), **font_state()}

def add_font(d):
    """Installs a font file, zip or folder, from a direct link, this PC, or a file the page sends."""
    link, folder = d.get("link", "").strip(), d.get("folder", "").strip().strip('"')
    if folder:
        root = Path(folder)
        if not root.is_dir(): raise ValueError("That folder wasn't found.")
        try: return font_pack((f.name, f.stat().st_size, f.read_bytes) for f in root.rglob("*") if f.is_file())
        except OSError: raise ValueError("That folder couldn't be read.")
    if link:
        if not link.lower().startswith(("http://", "https://")): raise ValueError("Enter a link that starts with https://")
        try:
            with urlopen(Request(link, headers={"User-Agent": "Mozilla/5.0 mgl"}), timeout=30) as r:
                named = r.headers.get_filename() or unquote(Path(urlparse(r.geturl()).path).name)
                data = r.read(150_000_001)
        except (OSError, ValueError, HTTPException): raise ValueError("Couldn't download that font. Check the link.")
    else: named, data = d["name"], base64.b64decode(d["data"])
    if len(data) > 150_000_000: raise ValueError("That file is over 150 MB.")
    if data[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                return font_pack((i.filename, i.file_size, lambda i=i: z.read(i)) for i in z.infolist()
                                 if not i.is_dir() and "__MACOSX" not in i.filename)
        except (OSError, RuntimeError, NotImplementedError, zipfile.BadZipFile, zlib.error):
            raise ValueError("That zip couldn't be read.")
    ext = font_ext(data)
    if not ext or len(data) > 30_000_000: raise ValueError("That isn't a font. Use a TTF, OTF, WOFF, WOFF2 or a zip of them.")
    family, *face = font_face(data, named)
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    if " " in face[0]:  # a single variable file needs its weight range recorded
        install_family(family, [(data, *face)])
        return {"name": family, "added": [family], **font_state()}
    name = (re.sub(r"[^\w .()-]+", "_", Path(named).stem)[:60].strip(" .") or "font") + ext
    (FONT_DIR / name).write_bytes(data)
    return {"name": name, "added": [name], **font_state()}

def remove_font(name):
    if name in font_faces():
        path = FONT_DIR / name
        shutil.rmtree(path) if path.is_dir() else path.unlink()
    return font_state()

def pe_icon(path):
    """The largest icon inside a Windows program, as (bytes, extension), or None."""
    try:
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            u16 = lambda o: struct.unpack_from("<H", m, o)[0]
            u32 = lambda o: struct.unpack_from("<I", m, o)[0]
            coff = u32(0x3C) + 4
            if m[:2] != b"MZ" or m[coff - 4:coff] != b"PE\0\0": return None
            opt = coff + 20
            res = u32(opt + (96 if u16(opt) == 0x10B else 112) + 16)
            sections = [struct.unpack_from("<IIII", m, opt + u16(coff + 16) + 40 * i + 8) for i in range(u16(coff + 2))]
            at = lambda rva: next(raw + rva - va for size, va, rawsize, raw in sections if va <= rva < va + max(size, rawsize))
            base = at(res)
            def entries(o): return [(u32(o + 16 + 8 * i), u32(o + 20 + 8 * i)) for i in range(u16(o + 12) + u16(o + 14))]
            def data(o):
                for _ in range(3):
                    if o & 0x80000000: o = entries(base + (o & 0x7FFFFFFF))[0][1]
                start = at(u32(base + o))
                return m[start:start + u32(base + o + 4)]
            types = dict(entries(base))
            group = data(entries(base + (types[14] & 0x7FFFFFFF))[0][1])  # the first group is the one Windows shows
            icons = dict(entries(base + (types[3] & 0x7FFFFFFF)))
            listed = [group[6 + 14 * i:20 + 14 * i] for i in range(struct.unpack_from("<H", group, 4)[0])]
            best = max(listed, key=lambda e: (e[0] or 256, struct.unpack_from("<H", e, 6)[0]))
            image = data(icons[struct.unpack_from("<H", best, 12)[0]])
            if image.startswith(b"\x89PNG"): return image, ".png"
            return struct.pack("<HHH", 0, 1, 1) + best[:8] + struct.pack("<II", len(image), 22) + image, ".ico"
    except (OSError, ValueError, KeyError, IndexError, StopIteration, struct.error): return None

def exe_icon(g):
    """Puts the program's own icon in the game's icon slot. False if it has none."""
    path = os.path.join(g["folder"], g["exe"])
    if not os.path.isfile(path): return False
    found = pe_icon(path)
    if not found:
        png = launcher_icon(path)  # Windows' own answer, for scripts and shortcuts
        if not png: return False
        found = png, ".png"
    folder = LIB / (g.get("dir") or g["id"])
    name, old = f"exe_icon_{hashlib.sha1(found[0]).hexdigest()[:10]}{found[1]}", g["art"].get("icon", "")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(found[0])
    if old and old != name and not is_url(old) and not Path(old).is_absolute(): (folder / old).unlink(missing_ok=True)
    g["art"]["icon"] = name
    return True

def reset_icon(gid):
    with LOCK:
        if gid in MOVING: raise ValueError("This game is being moved.")
        if not exe_icon(find(gid)): raise ValueError("No icon could be read from the game's executable.")
        save()
    return {}

def fill_exe_icons():
    """Once for each game, so an icon you remove later stays removed."""
    changed = False
    for g in db["games"]:
        if g.get("icon_checked") or not os.path.isfile(os.path.join(g["folder"], g["exe"])): continue
        try:
            if not g["art"].get("icon"): exe_icon(g)
        except OSError: continue
        g["icon_checked"] = changed = True
    if changed: save()

def running_ids():
    """Only the game's own executable counts as running, never its launcher."""
    paths = set(process_paths()) if os.name == "nt" else set()
    running, starting = [], []
    for g in list(db["games"]):
        exe = os.path.normcase(os.path.join(g["folder"], g["exe"]))
        proc = PROCS.get(g["id"])
        until = STARTED.get(g["id"], 0)
        if exe in paths or (proc and proc.poll() is None):
            STARTED.pop(g["id"], None)  # seen: revert as soon as it closes
            running.append(g["id"])
            if g["id"] not in SEEN:
                SEEN.add(g["id"])
                with LOCK:
                    g["last_played"] = time.time()
                    save()
        else:
            SEEN.discard(g["id"])
            if time.time() < until: starting.append(g["id"])
    return {"running": running, "starting": starting}

def busy(gid):
    return any(gid in ids for ids in running_ids().values())

def web_link(target):
    if re.match(r"^https?://", target, re.I): return target
    domain = r"^(www\.)?[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}(:\d+)?([/?#]\S*)?$"
    local = r"\.(exe|bat|cmd|lnk|url|pdf|txt)$"
    if re.match(domain, target, re.I) and not re.search(local, target, re.I) and not os.path.exists(target):
        return "https://" + target
    return ""

def frame_blocked(url):
    """True when the site's headers forbid showing it inside another page."""
    try:
        with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0 mgl"}), timeout=8) as r:
            policy = " ".join(r.headers.get_all("Content-Security-Policy") or [])
            return bool(r.headers.get("X-Frame-Options")) or "frame-ancestors" in policy.lower()
    except Exception: return True  # can't check, so use the normal browser

def app_window(link):
    """Last resort outside the app: a window with no tabs or address bar."""
    if os.name == "nt":
        for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            edge = Path(os.environ.get(var, "")) / "Microsoft/Edge/Application/msedge.exe"
            if edge.is_file():
                subprocess.Popen([str(edge), "--app=" + link, "--window-size=1000,750"])
                return
    webbrowser.open(link)

VIEWS = {}  # key -> a document the viewer may read
VIEW_LOCK, WINDOW, HOOKED = threading.Lock(), [], []
EMBEDDED, CLOSED = [], [0]  # [launcher, viewer] window handles; the newest page closed
TEMP = []  # downloaded PDFs being read; removed when mgl closes

def view_url(path):
    """An address on this helper that shows one local document."""
    key = secrets.token_urlsafe(18)
    VIEWS[key] = Path(path)
    return f"/view?k={key}"

def fetch_pdf(link):
    """A linked PDF, downloaded so it can be read inside mgl. None for an ordinary page."""
    try:
        with urlopen(Request(link, headers={"User-Agent": "Mozilla/5.0 mgl"}), timeout=15) as r:
            named = r.headers.get_filename() or unquote(urlparse(r.geturl()).path)
            if r.headers.get_content_type() != "application/pdf" and not named.lower().endswith(".pdf"): return None
            data = r.read(300_000_001)
    except (OSError, ValueError): return None  # let the window try the link itself
    if len(data) > 300_000_000 or not data.startswith(b"%PDF"): return None
    if not TEMP:
        TEMP.append(Path(tempfile.mkdtemp(prefix="mgl_view_")))
        atexit.register(shutil.rmtree, TEMP[0], ignore_errors=True)
    path = TEMP[0] / (hashlib.sha256(link.encode()).hexdigest()[:24] + ".pdf")
    path.write_bytes(data)
    return path

def win_user32():
    import ctypes
    from ctypes import wintypes as w
    u = ctypes.WinDLL("user32")
    u.SetParent.restype, u.SetParent.argtypes = w.HWND, [w.HWND, w.HWND]
    u.GetClientRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
    u.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
    u.FindWindowW.restype, u.FindWindowW.argtypes = w.HWND, [w.LPCWSTR, w.LPCWSTR]
    return u, ctypes, w

def window_handle(window):
    try: return window.native.Handle.ToInt64()
    except Exception: return win_user32()[0].FindWindowW(None, window.title)

def embed(window, rect):
    """Makes a frameless window a child of the launcher, inside the viewer's frame (Windows only)."""
    if os.name != "nt": return False
    u, ctypes, w = win_user32()
    main, child = own_windows(hidden=True), window_handle(window)
    if not main or not child: return False
    get = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)
    put = getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)
    get.restype, get.argtypes = ctypes.c_ssize_t, [w.HWND, ctypes.c_int]
    put.restype, put.argtypes = ctypes.c_ssize_t, [w.HWND, ctypes.c_int, ctypes.c_ssize_t]
    # no popup, title bar or borders; a child that clips its neighbours
    put(child, -16, (get(child, -16) & ~(0x80000000 | 0x00CF0000)) | 0x40000000 | 0x04000000)
    put(main[0], -16, get(main[0], -16) | 0x02000000)  # the page doesn't paint over it
    u.SetParent(child, main[0])
    EMBEDDED[:] = [main[0], child]
    place(rect)
    return True

def place(rect):
    """rect: left, top, width, height as parts of the launcher window."""
    if len(EMBEDDED) != 2: return {}
    u, ctypes, w = win_user32()
    main, child = EMBEDDED
    area = w.RECT()
    u.GetClientRect(main, ctypes.byref(area))
    x, y, width, height = (float(v) for v in rect)
    u.SetWindowPos(child, None, round(x * area.right), round(y * area.bottom),
                   round(width * area.right), round(height * area.bottom), 0x60)  # on top, shown
    return {}

def close_viewer():
    EMBEDDED.clear()
    while WINDOW:
        try: WINDOW.pop().destroy()
        except Exception: pass

def app_mode():
    web = sys.modules.get("webview")
    return web if PICKER and web and web.windows else None

def make_window(web, name, address, **options):
    window = web.create_window(name, address, **options)
    if not window: raise RuntimeError("no window")
    WINDOW.append(window)
    window.events.closed += lambda: window in WINDOW and WINDOW.remove(window)
    window.events.shown.wait(15)
    return window

def viewer_open(seq, address, title, rect, bg):
    """Opens a page in the viewer's frame. A titled window of its own is the fallback."""
    web = app_mode()
    local = address.startswith("/view?k=")
    if not web or not (local or re.match(r"^https?://", address, re.I)): return {}
    if local: address = f"http://127.0.0.1:{PORT}{address}"
    settings = getattr(web, "settings", None)
    if settings is not None:  # links that want a new window stay in this one
        for key, value in (("OPEN_EXTERNAL_LINKS_IN_BROWSER", False), ("ALLOW_DOWNLOADS", True)):
            if key in settings: settings[key] = value
    title = re.sub(r"\s+", " ", title or "").strip()[:80] or "Viewer"
    name = f"{title} - mgl viewer"  # must not start like the launcher's own title
    back = bg if re.fullmatch(r"#[0-9a-fA-F]{6}", bg or "") else "#21253b"
    with VIEW_LOCK:
        if seq <= CLOSED[0]: return {}  # closed again before it got here
        close_viewer()
        try:
            if not HOOKED:
                web.windows[0].events.closed += close_viewer
                HOOKED.append(True)
            window = make_window(web, name, address, width=800, height=600, frameless=True, easy_drag=False, background_color=back)
            try:
                if embed(window, rect): return {"embedded": True}
            except Exception: pass
            close_viewer()  # a frameless window on its own couldn't be closed
            make_window(web, name, address, width=1000, height=700, background_color=back)
            return {"separate": True}
        except Exception:
            close_viewer()
            return {}

def viewer_close(seq):
    with VIEW_LOCK:
        CLOSED[0] = max(CLOSED[0], seq)
        close_viewer()
    return {}

def viewer_back():
    if WINDOW:
        try: WINDOW[-1].evaluate_js("history.back()")
        except Exception: pass
    return {}

def open_link(link, title="", framed=True, browser=False):
    """Shows a web page or linked PDF without leaving mgl, as far as that is possible."""
    link = web_link(link) or as_link(link)
    if not link: raise ValueError("That isn't a web link.")
    app = app_mode() and not browser  # browser: the app couldn't open its window
    pdf = fetch_pdf(link)
    if pdf:
        address = view_url(pdf)
        return {"native": address} if app else {"view": address}
    if app: return {"native": link}
    # in a normal browser: show it in the page's own window unless the site refuses
    if framed and not frame_blocked(link): return {"url": link}
    app_window(link)
    return {"external": True}

def open_document(path, title):
    """A document on this PC: in mgl when it can be drawn, otherwise in its own program."""
    path = Path(path)
    if path.suffix.lower() in IN_VIEWER:
        address = view_url(path.resolve())
        return {"native": address} if app_mode() else {"view": address}
    if os.name == "nt": os.startfile(path)
    else: webbrowser.open(path.resolve().as_uri())
    return {"external": True}

def shortcut_link(path):
    """The web address inside a .url shortcut, or ""."""
    try: text = Path(path).read_text("utf-8", "replace")
    except OSError: return ""
    m = re.search(r"^URL=(https?://\S+)", text, re.M | re.I)
    return m[1] if m else ""

def open_manual(gid):
    g = find(gid)
    target, title = g["art"].get("manual", ""), g["name"] + " manual"
    if is_url(target): return open_link(target if target.lower().startswith("http") else "https://" + target, title)
    f = gdir(gid) / target
    if not target or not f.is_file() or f.suffix.lower() not in MANUALS: raise ValueError("Manual not found. Choose it again.")
    return open_document(f, title)

def as_link(v):
    """A web address as a full https link, or "" for anything on this PC."""
    if re.match(r"^https?://\S+$", v, re.I): return v
    if re.match(r"^(www\.\S+|[a-z0-9-]+(\.[a-z0-9-]+)+/\S+)$", v, re.I) and not os.path.exists(v): return "https://" + v
    return ""

def run_tool(gid, tid):
    g = find(gid)
    if tid == "store" and g.get("store_status") == "Abandonware": raise ValueError("Abandonware has no store page.")
    t = {"target": g.get("store", "")} if tid == "store" else next((t for t in g.get("tools", []) if t["id"] == tid), None)
    target = (t or {}).get("target", "").strip().strip('"')
    # a bare file name is a copy kept in the game's assets folder
    kept = tid != "store" and target and Path(target).name == target and (gdir(gid) / target).is_file()
    if kept: target = str(gdir(gid) / target)
    title = g["name"] + " " + ("store" if tid == "store" else (t or {}).get("label") or "page")
    link = "" if kept else web_link(target) or as_link(target)
    if not link and target.lower().endswith(".url"): link = shortcut_link(target)
    if link: return open_link(link, title)
    if os.path.isfile(target) and Path(target).suffix.lower() in IN_VIEWER: return open_document(target, title)
    if re.match(r"^[a-z][a-z0-9.+-]+://", target, re.I) and not target.lower().startswith("file:"):
        webbrowser.open(target)
    elif os.path.isdir(target):
        # the trailing separator stops Windows from running a program that shares the folder's name
        if os.name == "nt": os.startfile(os.path.join(target, ""))
        else: webbrowser.open(Path(target).resolve().as_uri())
    elif os.path.isfile(target):
        if os.name == "nt": os.startfile(target, cwd=os.path.dirname(target))
        else: subprocess.Popen([target], cwd=os.path.dirname(target))
    else: raise ValueError("File, folder or link not found. Fix it in Game Settings.")
    return {}

def through_service(command):
    """A shortcut file, a launcher link such as steam://..., or a command line."""
    plain = command.strip('"')
    if os.path.isfile(plain) or re.match(r"^[a-z][a-z0-9.+-]+://", plain, re.I):
        if os.name == "nt": os.startfile(plain)
        else: webbrowser.open(plain)
    else:
        try: subprocess.Popen(command if os.name == "nt" else shlex.split(command))
        except (OSError, ValueError) as e: raise ValueError(f"Couldn't run the service shortcut or command. ({e})")

def start_game(gid):
    if busy(gid): raise ValueError("This game is already running or starting.")
    if gid in MOVING: raise ValueError("This game is being moved.")
    g = find(gid)
    command, mode = g.get("service_cmd", "").strip(), g.get("launch_mode")
    PROCS.pop(gid, None)
    if mode == "service" and command:
        through_service(command)
        STARTED[gid] = time.time() + 60
        return {}
    via_launcher = mode == "launcher" and g.get("launcher")
    target = Path(g["folder"]) / (g["launcher"] if via_launcher else g["exe"])
    if not target.is_file(): raise ValueError("File not found. Fix its path in Game Settings.")
    if os.name == "nt": os.startfile(target, cwd=str(target.parent))  # handles admin prompts
    else:
        proc = subprocess.Popen([str(target)], cwd=target.parent)
        if not via_launcher: PROCS[gid] = proc
    STARTED[gid] = time.time() + (60 if via_launcher else 20)
    return {}

def launch(gid):
    g = find(gid)
    if g.get("steam_missing"):  # uninstalled in Steam: offer to put it back
        through_service(f"steam://install/{int(g['steam_managed'])}")
        return {}
    start_game(gid)
    with LOCK:
        find(gid)["last_played"] = time.time()
        save()
    return {}

def copy_with_progress(src, dst):
    with open(src, "rb") as a, open(dst, "wb") as b:
        while chunk := a.read(4 * 1024 * 1024):
            b.write(chunk)
            PROGRESS["done"] += len(chunk)
    shutil.copystat(src, dst)
    return dst

# A "folder link" (a junction on Windows) stays at a moved game's old location, so launchers still find it.
def is_link(path):
    try: st = os.lstat(path)
    except OSError: return False
    return stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) == 0xA0000003  # junction

def make_link(link, target):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else: os.symlink(target, link, target_is_directory=True)

def drop_link(link):
    """Removes only the link itself, never the files it points to."""
    if not is_link(link): return
    if os.name == "nt": os.rmdir(link)
    else: os.unlink(link)

def points_to(link, folder):
    real = lambda p: os.path.normcase(os.path.realpath(p))
    return is_link(link) and real(link) == real(folder)

def remove_tree(path):
    """rmtree that also removes read-only files, which Windows otherwise refuses to delete."""
    def retry(func, p, _):
        os.chmod(p, os.stat(p).st_mode | stat.S_IWRITE)
        func(p)
    shutil.rmtree(path, onerror=retry)

def move(gid, dest, keep=True):
    g = find(gid)
    src, parent = Path(g["folder"]), Path(dest.strip().strip('"')).resolve()
    target = parent / src.name
    home = Path(g["link"]) if g.get("link") else None  # where an earlier move left a link
    if home and not points_to(home, src): home = None  # replaced or removed since: leave it alone
    if not home:  # a link Game Mover made, found through its library folders
        home = next((Path(f) / src.name for f in library_folders() if points_to(Path(f) / src.name, src)), None)
    if not module_on("game_mover"): raise ValueError("Install and enable the Game Mover module to move games.")
    keep = bool(home) or (bool(keep))  # an existing link follows the game
    if busy(gid): raise ValueError("Close the game before moving it.")
    if not src.is_dir() or not dest.strip() or not parent.is_dir():
        raise ValueError("Source or destination folder not found.")
    if src == Path(src.anchor) or src == Path.home() or src == HOME or src in HOME.parents:
        raise ValueError("That folder is too broad to move safely.")
    if parent == src or src in parent.parents: raise ValueError("Can't move a folder into itself.")
    returning = points_to(target, src)  # moving back onto its own link
    if not returning and (target.exists() or is_link(target)): raise ValueError(f"{target} already exists.")
    with LOCK:
        if MOVING: raise ValueError("Another move is still running.")
        MOVING.add(gid)
        PROGRESS.clear()
        PROGRESS.update(done=0, total=0, stage="Preparing")
    BUSY.touch()
    warning, moved = "", False
    try:
        if returning:
            drop_link(target)
            home = None
        try:
            os.rename(src, target)  # instant on the same drive
        except OSError as e:
            if e.errno != errno.EXDEV and getattr(e, "winerror", 0) != 17:
                raise ValueError(f"Couldn't move. Close the game and try again. ({e})")
            PROGRESS["total"] = info(gid)["size"]
            if PROGRESS["total"] > shutil.disk_usage(parent).free:
                raise ValueError("Not enough free space on that drive.")
            try:
                PROGRESS["stage"] = "Copying"
                shutil.copytree(src, target, symlinks=True, copy_function=copy_with_progress)
            except Exception as err:
                try: remove_tree(target)
                except OSError: pass
                raise ValueError(f"Copy failed, original left untouched. ({err})")
            PROGRESS["stage"] = "Removing the old files"
            try: remove_tree(src)
            except OSError: warning = f"Moved, but some old files remain in {src}."
        moved = True
        link = None
        spot = home or src  # the first location stays the address launchers know
        if keep and not returning and spot != target:
            try:
                if home: drop_link(home)
                make_link(spot, target)
                link = spot
            except OSError as e:
                warning = f"{warning} Moved, but couldn't leave a folder link at {spot}. ({e})".strip()
        elif home:
            try: drop_link(home)  # it would point nowhere now
            except OSError: warning = f"{warning} An old folder link remains at {home}.".strip()
        with LOCK:
            for other in db["games"]:  # includes games nested inside the moved folder
                p = Path(other["folder"])
                if p == src or src in p.parents:
                    other["folder"] = str(target / p.relative_to(src))
                    found = folder_service(other["folder"])
                    if found: other["service"] = found
                    if p == src:
                        if link: other["link"] = str(link)
                        else: other.pop("link", None)
                s = Path(other.get("service_cmd", "").strip('"'))
                if s.is_absolute() and src in s.parents: other["service_cmd"] = str(target / s.relative_to(src))
                for t in other.get("tools", []):
                    a = Path(t.get("target", ""))
                    if a.is_absolute() and src in a.parents: t["target"] = str(target / a.relative_to(src))
                for slot, name in other["art"].items():  # art stored inside the moved folder
                    a = Path(name)
                    if a.is_absolute() and src in a.parents:
                        other["art"][slot] = str(target / a.relative_to(src))
            save()
    finally:
        if returning and not moved and not is_link(target) and not target.exists():
            make_link(target, src)  # the move failed, so put the link back
        MOVING.discard(gid)
        BUSY.unlink(missing_ok=True)
    return {"game": find(gid), "warning": warning}

def steam_installed(folder):
    """True only if Steam lists this folder as one of its installs. A steam:// shortcut or a copy
    placed in a Steam library doesn't count."""
    parts = Path(folder).parts
    for i in range(len(parts) - 2):
        if (parts[i].lower(), parts[i + 1].lower()) != ("steamapps", "common"): continue
        for acf in Path(*parts[:i + 1]).glob("appmanifest_*.acf"):
            try: text = acf.read_text("utf-8", "replace")
            except OSError: continue
            found = re.search(r'"installdir"\s+"([^"]*)"', text)
            if found and found[1].lower() == parts[i + 2].lower(): return True
    return False

def move_info(gid):
    g = find(gid)
    folder, link = Path(g["folder"]), g.get("link", "")
    if not (link and points_to(link, folder)):
        link = next((str(Path(f) / folder.name) for f in library_folders() if points_to(Path(f) / folder.name, folder)), "")
    steam = steam_installed(folder) or bool(link) and steam_installed(link)
    managed = not link and "steam" not in db.get("disabled", []) and not g.get("steam_missing") and g.get("steam_managed")
    return {"module": module_on("game_mover"), "link": link, "steam": steam, "appid": managed or 0,
            "folders": [f for f in library_folders() if os.path.isdir(f) and Path(f).resolve() != folder.parent]}

def module_exe(mid):
    usual = MODULE_DIR / mid / MODULES[mid]["exe"]
    others = [] if usual.is_file() else sorted((MODULE_DIR / mid).glob("*.exe"))
    return others[0] if len(others) == 1 else usual

def module_on(mid): return module_exe(mid).is_file() and mid not in db.get("disabled", [])

def toggle_module(mid):
    if mid != "steam": MODULES[mid]  # unknown ids fail here
    with LOCK:
        db["disabled"] = sorted(set(db.get("disabled", [])) ^ {mid})
        save()
    return modules()

def library_folders():
    """Library folders set up in Game Mover, read from its game_mover.json."""
    try:
        data = json.loads((MODULE_DIR / "game_mover" / "game_mover.json").read_text("utf-8-sig"))
        return [str(Path(f)) for l in data["launchers"].values() for f in l["libraryFolders"]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError): return []

def modules():
    return [{"id": mid, "name": m["name"], "author": m["author"], "about": m["about"], "url": m["url"], "exe": m["exe"],
             "folder": str(MODULE_DIR / mid), "installed": module_exe(mid).is_file(), "enabled": mid not in db.get("disabled", []),
             "config": (MODULE_DIR / mid / m["config"]).is_file()} for mid, m in MODULES.items()]

def install_module(mid, path):
    """Copies the program, and its settings file if one sits next to it, into modules/<id>."""
    m, src = MODULES[mid], Path(path.strip().strip('"'))
    if not src.is_file() or src.suffix.lower() != ".exe": raise ValueError(f"Choose {m['exe']}.")
    target = module_exe(mid)
    target.parent.mkdir(parents=True, exist_ok=True)
    for a, b in ((src, target), (src.parent / m["config"], target.parent / m["config"])):
        if a.is_file() and a.resolve() != b.resolve(): shutil.copy2(a, b)
    return modules()

def download_module(mid):
    """Fetches the program from its latest official release into modules/<id>."""
    m, target = MODULES[mid], module_exe(mid)
    def get(url):
        with urlopen(Request(url, headers={"User-Agent": "mgl"}), timeout=60) as r: return r.read()
    try:
        assets = json.loads(get(m["release"]))["assets"]
        names = {a["name"].lower(): a for a in assets}
        asset = names.get(m["exe"]) or next(a for n, a in names.items() if n.endswith(".zip"))
        data = get(asset["browser_download_url"])
        digest = asset.get("digest") or ""
        if digest.startswith("sha256:") and hashlib.sha256(data).hexdigest() != digest[7:]:
            raise ValueError("The download is damaged.")
        if asset["name"].lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                data = z.read(next(n for n in z.namelist() if Path(n).name.lower() == m["exe"]))
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_suffix(".part")
        part.write_bytes(data)
        os.replace(part, target)
    except StopIteration: raise ValueError(f"The latest release has no {m['exe']}.")
    except (OSError, KeyError, zipfile.BadZipFile) as e: raise ValueError(f"Download failed. ({e})")
    return modules()

ICONS = {}

def launcher(lid):
    for l in db["settings"].get("launchers", []):
        if l["id"] == lid: return l
    raise ValueError("Launcher not found. Save your settings first.")

def open_launcher(lid):
    path = launcher(lid).get("path", "").strip().strip('"')
    if not os.path.isfile(path): raise ValueError("Launcher file not found. Fix it in Global Settings.")
    if os.name == "nt": os.startfile(path, cwd=os.path.dirname(path))
    else: subprocess.Popen([path], cwd=os.path.dirname(path))
    return {}

def launcher_icon(path):
    """The program's own icon as PNG bytes, or b"" if Windows can't give one."""
    path = path.strip().strip('"')
    if os.name != "nt" or not os.path.isfile(path): return b""
    if path not in ICONS:
        script = ("Add-Type -AssemblyName System.Drawing;"
                  "$b=[System.Drawing.Icon]::ExtractAssociatedIcon($env:MAIO_ICON).ToBitmap();"
                  "$m=New-Object IO.MemoryStream;$b.Save($m,[System.Drawing.Imaging.ImageFormat]::Png);"
                  "[Convert]::ToBase64String($m.ToArray())")
        out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                             env={**os.environ, "MAIO_ICON": path}, creationflags=subprocess.CREATE_NO_WINDOW)
        try: ICONS[path] = base64.b64decode(out.stdout.strip())
        except ValueError: return b""
    return ICONS[path]

def remove_module(mid):
    try: module_exe(mid).unlink(missing_ok=True)  # its settings file stays
    except OSError: raise ValueError("Close the program first, then remove it.")
    return modules()

def open_module(mid):
    exe = module_exe(mid)
    if not module_on(mid): raise ValueError("That module isn't installed or is disabled.")
    if os.name != "nt": raise ValueError("This module only runs on Windows.")
    os.startfile(exe, cwd=str(exe.parent))
    return {}

ART_BACKUP = {}  # artwork as it was when editing started, so Cancel can put it back

def own_copy(name):
    """True for a file mgl keeps in the game's assets folder, as opposed to a link or a file elsewhere."""
    return bool(name) and not is_url(name) and not Path(name).is_absolute()

def art_snapshot(gid):
    with LOCK:
        g = find(gid)
        art, crop = dict(g["art"]), dict(g.get("logo_crop") or {})
        files = {n: (gdir(gid) / n).read_bytes() for n in {*art.values(), *crop.values()} if own_copy(n) and (gdir(gid) / n).is_file()}
        ART_BACKUP[gid] = {"art": art, "crop": crop, "files": files}  # replacing art deletes old copies, so keep them
    return {}

def art_restore(gid):
    with LOCK:
        if gid in MOVING: raise ValueError("This game is being moved.")
        g, old = find(gid), ART_BACKUP.pop(gid, None)
        if not old: return {}
        folder = gdir(gid)
        added = {*g["art"].values(), *(g.get("logo_crop") or {}).values()} - {*old["art"].values(), *old["crop"].values()}
        for name, data in old["files"].items():
            folder.mkdir(parents=True, exist_ok=True)
            if not (folder / name).is_file() or (folder / name).read_bytes() != data: (folder / name).write_bytes(data)
        for name in added:
            if own_copy(name): (folder / name).unlink(missing_ok=True)
        g["art"] = old["art"]
        if old["crop"]: g["logo_crop"] = old["crop"]
        else: g.pop("logo_crop", None)
        save()
    return {}

def crop_logo(gid, data):
    """Saves a cropped copy of the logo. The full image is remembered, so the crop can be redone or undone."""
    head = "data:image/png;base64,"
    with LOCK:
        g = find(gid)
        if gid in MOVING: raise ValueError("This game is being moved.")
        now, crop = g["art"].get("logo", ""), g.get("logo_crop") or {}
        if not now: raise ValueError("This game has no logo.")
        full = crop["from"] if crop.get("to") == now else now
        name = ""
        if data:  # no data means "go back to the full logo"
            png = base64.b64decode(data[len(head):]) if data.startswith(head) else b""
            if not png.startswith(b"\x89PNG"): raise ValueError("That crop couldn't be saved.")
            name = f"crop_logo_{hashlib.sha1(png).hexdigest()[:10]}.png"
            (gdir(gid)).mkdir(parents=True, exist_ok=True)
            (gdir(gid) / name).write_bytes(png)
        if now.startswith("crop_logo_") and now != name: (gdir(gid) / now).unlink(missing_ok=True)
        g["art"]["logo"] = name or full
        if name: g["logo_crop"] = {"from": full, "to": name}
        else: g.pop("logo_crop", None)
        save()
    return {}

def delete(gid):
    with LOCK:
        if gid in MOVING: raise ValueError("This game is being moved.")
        folder = gdir(gid)
        appid = find(gid).get("steam_managed")
        if appid: db["steam_ignored"] = sorted(set(db.get("steam_ignored", [])) | {appid})  # don't add it back
        db["games"].remove(find(gid))
        shutil.rmtree(folder, ignore_errors=True)  # art copies only, never game files
        save()
    return {}

def meta(d):
    with LOCK:
        g = find(d["id"])
        g.update({k: d[k] for k in META if k in d})
        g["name"] = str(d.get("name", "")).strip() or g["name"]
        save()
    return {}

def settings(d):
    db["settings"] = d
    save()
    return {}

def fetch(url, data=None, headers={}):
    try:
        with urlopen(Request(url, data=data, headers={"User-Agent": "mgl", **headers}), timeout=15) as r:
            return json.loads(r.read())
    except (OSError, ValueError): raise ValueError("Couldn't reach the information source. Check your connection and API keys.")

def github_info(link):
    """Name, latest version and author of the project a GitHub link points to."""
    m = re.match(r"(?:https?://)?(?:www\.)?github\.com/([\w-]+)/([\w.-]+)", link.strip(), re.I)
    if not m: raise ValueError("Enter a link like https://github.com/author/project")
    base = f"https://api.github.com/repos/{m[1]}/{m[2].removesuffix('.git')}"
    def get(url):
        try:
            with urlopen(Request(url, headers={"User-Agent": "mgl", "Accept": "application/vnd.github+json"}), timeout=15) as r:
                return json.loads(r.read())
        except OSError as e:
            code = getattr(e, "code", 0)
            if code == 404: raise ValueError("GitHub has no public project at that link.")
            if code in (403, 429): raise ValueError("GitHub's hourly limit was reached. Try again later.")
            raise ValueError("Couldn't reach GitHub. Check your connection.")
        except ValueError: raise ValueError("GitHub sent an unreadable answer. Try again later.")
    repo = get(base)
    releases = [r for r in get(base + "/releases?per_page=20") if not r.get("draft")]
    latest = next((r for r in releases if not r.get("prerelease")), releases[0] if releases else None)
    tags = [] if latest else get(base + "/tags?per_page=1")
    version = latest["tag_name"] if latest else tags[0]["name"] if tags else ""
    return {"name": repo["name"], "version": version, "author": repo["owner"]["login"]}

def api_on(name):
    return name not in db.get("apis_off", [])

def api_toggle(name):
    if name not in services(): raise ValueError("Unknown service.")
    with LOCK:
        db["apis_off"] = sorted(set(db.get("apis_off", [])) ^ {name})
        save()
    return db["apis_off"]

# Web services are one file each. A deleted file is a service removed.
def host():
    """What a web service module can use from mgl."""
    return SimpleNamespace(**globals())

def helper(name):
    found = discover().get(("helper", name.lstrip("_")))
    try: return load_file(found[0])
    except Exception: raise ValueError(f"The {name.lstrip('_')} helper module is missing or broken.")

def services():
    """Every web service whose file is present, in search order."""
    found = {}
    for (kind, sid), (path, info) in discover().items():
        if kind != "webservice": continue
        try: found[sid] = load_file(path)
        except Exception: continue  # a broken file must not stop mgl
    return dict(sorted(found.items(), key=lambda x: x[1].INFO.get("order", 99)))

def web_service(sid):
    module = services().get(sid)
    if not module: raise ValueError("That web service isn't installed.")
    if not api_on(sid): raise ValueError(f"{module.INFO['name']} is disabled.")
    return module

def by_source(source):
    for sid, module in services().items():
        if module.INFO["source"] == source: return web_service(sid)
    raise ValueError(f"The {source} web service isn't installed.")

def service_list():
    return [{**{k: v for k, v in m.INFO.items() if k != "order"}, "script": hasattr(m, "SCRIPT")} for m in services().values()]

def service_call(d):
    action = getattr(web_service(d["name"]), "ACTIONS", {}).get(d["action"])
    if not action: raise ValueError("That service can't do that.")
    return action(host(), d.get("args", {}))

def web_art(gid, source, ref, missing=False, force=False):
    return by_source(source).art(host(), gid, ref, missing=missing, force=force)

def drop_art(gid):
    """Removes artwork an earlier match downloaded, when a new match brings none."""
    if gid in MOVING: raise ValueError("This game is being moved.")
    return keep_art(gid, {}, False, False)

def linked_art(gid):
    """[source, reference] for each enabled service this game already points to."""
    game, found = find(gid), []
    for sid, module in services().items():
        ref = api_on(sid) and hasattr(module, "linked") and module.linked(game)
        if ref: found.append([module.INFO["source"], ref])
    return sorted(found, key=lambda x: x[0] != "Steam")

SEARCHES = {}  # searches in flight, so the page can show what each source is doing

def match_search(q, art=False, sid=""):
    """Asks every installed source at once. Results keep a fixed order, whichever answers first."""
    q = q.strip()
    jobs, progress = [], {}
    for name, module in services().items():
        if not api_on(name) or not hasattr(module, "job"): continue
        work = module.job(host(), q, art)
        if not work: continue
        label = module.INFO["source"]
        progress[label] = {"state": "busy", "note": work[0], "count": 0}
        jobs.append((label, work[1]))

    def attempt(item):
        label, run = item
        def tried(done, total): progress[label]["note"] = f"Checked {done} of {total} likely page addresses"
        try:
            found = run(tried)
            progress[label] = {"state": "done", "note": "", "count": len(found)}
            return found, ""
        except (ValueError, KeyError, TypeError) as e:
            progress[label] = {"state": "failed", "note": "", "count": 0}
            return [], f"{label}: {e}"
    if sid: SEARCHES[sid] = progress
    try:
        with ThreadPoolExecutor(max(len(jobs), 1)) as pool: done = list(pool.map(attempt, jobs))
    finally: SEARCHES.pop(sid, None)
    return {"results": [r for found, _ in done for r in found], "errors": [error for _, error in done if error]}

def search_progress(sid):
    return {name: dict(step) for name, step in list(SEARCHES.get(sid, {}).items())}

def match_details(source, mid):
    module = by_source(source)
    if not hasattr(module, "details"): raise ValueError(f"{source} has no game details.")
    return module.details(host(), mid)

def save_art(gid, tag, links, get, force, missing):
    ours, got = art_rule(find(gid), force, missing), {}
    for slot, url in links.items():
        if not ours(slot): continue
        try: data = get(url, 30_000_000)
        except OSError: continue
        ext = ".png" if data.startswith(b"\x89PNG") else ".jpg" if data.startswith(b"\xff\xd8") else ".webp" if data[8:12] == b"WEBP" else ""
        if not ext: continue  # not a picture
        name = f"{tag}_{slot}{ext}"
        gdir(gid).mkdir(parents=True, exist_ok=True)
        (gdir(gid) / name).write_bytes(data)
        got[slot] = name
    return keep_art(gid, got, force, missing)

AUTO_ART = ("steam_", "ea_", "gog_", "epic_", "ubi_", "bnet_")  # files a match downloaded, so a later match may replace them

def art_rule(g, force, missing):
    return lambda slot: not g["art"].get(slot) or (not missing and (force or g["art"][slot].startswith(AUTO_ART)))

def keep_art(gid, got, force, missing):
    with LOCK:
        g = find(gid)
        ours = art_rule(g, force, missing)
        for slot in SLOTS:
            old = g["art"].get(slot, "")
            if not missing and old.startswith(AUTO_ART) and old != got.get(slot) and (slot in got or not force):
                (gdir(gid) / old).unlink(missing_ok=True)
                del g["art"][slot]
        for slot, name in got.items():
            old = g["art"].get(slot, "")
            if old and old != name and not Path(old).is_absolute(): (gdir(gid) / old).unlink(missing_ok=True)
            if ours(slot): g["art"][slot] = name
        save()
    return {"count": len(got)}

# the program's two files: {part: (label, path under HOME, about)}
# ---- modules: found by what they declare, not by their file name ----
ENGINE_REL, INTERFACE_REL, STEAM_REL = "modules/engine/mAIO_engine.py", "modules/interface/web_nexus.html", "modules/integration/steam_library.py"
RENAMED = (("modules/web/", "modules/interface/"), ("modules/steam/", "modules/integration/"))  # before v0.0.412
PARTS = {"engine": ("Engine", ENGINE_REL, "Runs mgl: your library, launching and moving games."),
         "web": ("Interface", INTERFACE_REL, "Everything you see in the mgl window."),
         "steam": ("Steam Integration", STEAM_REL, "Keeps your library in step with the games installed in Steam.")}
KINDS_OF_MODULE = {"webservice": "Web service", "integration": "Integration", "helper": "Helper"}
LOADED, DECLARED = {}, {}  # path -> (time changed, module or INFO)

def declared_in(data):
    """The INFO block a module file declares, read without running the file."""
    for node in ast.parse(data).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "INFO" for t in node.targets):
            info = ast.literal_eval(node.value)
            if isinstance(info, dict) and info.get("kind") in KINDS_OF_MODULE and isinstance(info.get("id"), str): return info
    return None

def declared(path):
    try:
        stamp = path.stat().st_mtime_ns
        if DECLARED.get(path, (None,))[0] != stamp: DECLARED[path] = (stamp, declared_in(path.read_bytes()))
    except (OSError, SyntaxError, ValueError, TypeError): return None
    return DECLARED[path][1]

def number(version):
    return tuple(int(n) for n in re.findall(r"\d+", str(version)))

def module_paths():
    if not MODULE_DIR.is_dir(): return []
    return sorted(p for p in MODULE_DIR.rglob("*") if p.is_file() and "__pycache__" not in p.parts)

def discover():
    """{(kind, id): (path, INFO)} for every module file present. The newest wins if two claim one id."""
    found = {}
    for path in module_paths():
        if path.suffix.lower() != ".py" or path.parent == MODULE_DIR / "engine": continue
        info = declared(path)
        if not info: continue
        key = (info["kind"], info["id"])
        if key not in found or number(info.get("version")) > number(found[key][1].get("version")): found[key] = (path, info)
    return found

def load_file(path):
    stamp = path.stat().st_mtime_ns
    if LOADED.get(path, (None,))[0] != stamp:
        spec = importlib.util.spec_from_file_location("mgl_" + re.sub(r"\W", "_", path.stem), path)
        module = importlib.util.module_from_spec(spec)
        exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)  # no .pyc files beside the modules
        LOADED[path] = (stamp, module)
    return LOADED[path][1]

def interface_file():
    """web_nexus.html, or failing that the newest working page in modules/interface."""
    def works(p):
        try: return "__TOKEN__" in p.read_text("utf-8-sig")
        except (OSError, ValueError): return False
    usual = HOME / INTERFACE_REL
    if usual.is_file() and works(usual): return usual
    pages = [p for p in usual.parent.glob("*.html") if works(p)]
    return max(pages, key=lambda p: p.stat().st_mtime_ns) if pages else None

def part_path(part):
    if part == "web": return interface_file() or HOME / INTERFACE_REL
    if part == "steam":
        found = discover().get(("integration", "steam"))
        return found[0] if found else HOME / STEAM_REL
    return HOME / ENGINE_REL

def module_files():
    """Every file in the modules folder and what mgl does with it."""
    used, page, rows = discover(), interface_file(), []
    for path in module_paths():
        rel = path.relative_to(MODULE_DIR)
        top, info, ok = rel.parts[0], None, True
        if path == HOME / ENGINE_REL: use = "Engine, started by mgl.exe"
        elif top == "engine": ok, use = False, "Not used: mgl.exe only starts mAIO_engine.py"
        elif path == page: use = "Interface in use"
        elif path.suffix.lower() == ".html": ok, use = False, "Not used: spare or incomplete interface"
        elif path.suffix.lower() == ".py":
            info = declared(path)
            if not info: ok, use = False, "Not used: it declares no module (INFO)"
            elif used[(info["kind"], info["id"])][0] != path: ok, use = False, f"Not used: a newer file also provides {info['id']}"
            else:
                use = f"{KINDS_OF_MODULE[info['kind']]}: {info.get('name', info['id'])}"
                try: load_file(path)
                except Exception as e: ok, use = False, f"Broken, so not used: {type(e).__name__}: {e}"
                if info["kind"] == "integration" and info["id"] != "steam": ok, use = False, "Not used: mgl has no screen for this integration yet"
        elif path == KEYS: use = "Your saved API keys"
        elif top == "game_mover" and any(path == module_exe(mid) for mid in MODULES): use = "Game Mover program"
        elif top == "game_mover" and path.suffix.lower() == ".json": use = "Game Mover settings"
        else: ok, use = False, "Not used by mgl"
        rows.append({"file": rel.as_posix(), "use": use, "used": ok})
    return rows

# ---- updates: a zip may add, replace, move and remove files inside modules ----
def check_part(part, data):
    """Refuses a file that would stop mgl from starting or showing."""
    try:
        text = data.decode("utf-8-sig")
        if part == "engine":
            compile(data, "mAIO_engine.py", "exec")
            if "class Handler(" not in text or "class Server(" not in text: raise ValueError
        elif part == "steam":
            compile(data, "steam_library.py", "exec")
            if (declared_in(data) or {}).get("id") != "steam" or "def sync(" not in text: raise ValueError
        elif "__TOKEN__" not in text: raise ValueError
    except (ValueError, SyntaxError, TypeError): raise ValueError(f"That file isn't a working mgl {PARTS[part][0].lower()}.")

def safe_rel(rel):
    """True for a path an update may touch: inside modules, and not your keys or Game Mover."""
    parts = str(rel).split("/")
    return (len(parts) > 1 and parts[0] == "modules" and all(p not in ("", ".", "..") and not re.search(r'[\\:*?"<>|]', p) for p in parts)
            and parts[1].lower() not in ("game_mover", "api_library.json"))

def read_update(path):
    """What an update zip would do, fully checked before anything is changed."""
    try:
        with zipfile.ZipFile(path.strip().strip('"')) as z:
            names = z.namelist()
            found = min((n for n in names if n == ENGINE_REL or n.endswith("/" + ENGINE_REL)), key=len, default=None)
            if not found: raise ValueError("That zip isn't an mgl update.")
            base = found[:-len(ENGINE_REL)]
            plan = json.loads(z.read(base + "update.json")) if base + "update.json" in names else {}
            moves = [(a, b) for a, b in plan.get("move", [])]
            removes, legacy = list(plan.get("remove", [])), set(plan.get("legacy", []))
            files = {}
            for n in names:
                rel = n[len(base):]
                if n.startswith(base) and not n.endswith("/") and safe_rel(rel) and rel not in legacy and "__pycache__" not in rel:
                    files[rel] = z.read(n)
    except (OSError, zipfile.BadZipFile, TypeError, AttributeError): raise ValueError("That zip couldn't be read.")
    for rel in [x for pair in moves for x in pair] + removes:
        if not safe_rel(rel) or rel == ENGINE_REL: raise ValueError(f"That update tries to change {rel}, which isn't allowed.")
    pages = [r for r in files if r.endswith(".html") and r.startswith(("modules/interface/", "modules/web/"))]
    if not pages: raise ValueError("That zip isn't an mgl update.")
    check_part("engine", files[ENGINE_REL])
    for rel in pages: check_part("web", files[rel])
    for rel, data in files.items():
        if rel.endswith(".py"):
            try: compile(data, rel, "exec")
            except (SyntaxError, ValueError): raise ValueError(f"That update holds a broken file: {rel}")
    return {"files": files, "move": moves, "remove": removes}

def apply_plan(plan, backup):
    """Carries out an update. Everything replaced or removed is backed up, and put back if anything fails."""
    seen = set(db.get("files_seen", [])) | {f"modules/webservices/{n}" for n in db.get("services_seen", [])}
    undo = []  # (path, what it held, or None if it didn't exist)
    def keep(path):
        old = path.read_bytes() if path.is_file() else None
        undo.append((path, old))
        if old is not None:
            copy = backup / path.relative_to(HOME)
            copy.parent.mkdir(parents=True, exist_ok=True)
            if not copy.exists(): copy.write_bytes(old)
        return old
    def put(path, data):
        if keep(path) == data: return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    try:
        for a, b in plan["move"]:
            source, target = HOME / a, HOME / b
            if not source.is_file(): continue
            put(target, source.read_bytes())
            keep(source); source.unlink()
            if a in seen: seen.discard(a); seen.add(b)
        for rel in plan["remove"]:
            if (HOME / rel).is_file(): keep(HOME / rel); (HOME / rel).unlink()
            seen.discard(rel)
        present = discover()
        for rel, data in plan["files"].items():
            target, info = HOME / rel, declared_in(data) if rel.endswith(".py") and rel != ENGINE_REL else None
            twin = info and present.get((info["kind"], info["id"]))
            if twin and not target.is_file(): target = twin[0]  # you renamed it: update it where it is
            elif rel in seen and not target.is_file() and rel not in (ENGINE_REL, INTERFACE_REL): continue  # you deleted it
            put(target, data)
            seen.add(rel)
    except OSError as e:
        for path, old in reversed(undo):
            try:
                if old is None: path.unlink(missing_ok=True)
                else: path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(old)
            except OSError: pass
        raise ValueError(f"The update failed and was undone. ({e})")
    prune_modules()
    with LOCK:
        db["files_seen"] = sorted(seen)
        save()

def prune_modules():
    """Removes folders in modules that a move or removal left empty."""
    for folder in sorted((p for p in MODULE_DIR.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        if folder.name == "game_mover": continue
        try:
            for cache in folder.glob("__pycache__"): shutil.rmtree(cache, ignore_errors=True)
            folder.rmdir()  # only works when empty
        except OSError: pass

def migrate_folders():
    """web became interface and steam became integration. Also tidies what an older updater wrote."""
    for old, new in RENAMED:
        if not (HOME / old).is_dir(): continue
        files = [p.relative_to(HOME).as_posix() for p in (HOME / old).rglob("*") if p.is_file() and "__pycache__" not in p.parts]
        for rel in files:
            target = new + rel[len(old):]
            try: apply_plan({"move": [], "remove": [rel], "files": {}} if (HOME / target).is_file() and (HOME / target).stat().st_mtime_ns > (HOME / rel).stat().st_mtime_ns
                            else {"move": [(rel, target)], "remove": [], "files": {}}, BACKUPS / VERSION)
            except (OSError, ValueError): pass
    prune_modules()

def finish_update():
    """Older updaters don't know every folder or instruction, so the new engine completes the job."""
    if db.get("applied") == VERSION or not VERSIONS.is_dir(): return
    for z in VERSIONS.glob("*.zip"):
        try:
            if update_info(str(z))["new"] != VERSION: continue
            apply_plan(read_update(str(z)), BACKUPS / VERSION)
            db["applied"] = VERSION
            return save()
        except (OSError, ValueError, RuntimeError, NotImplementedError): continue

def part_version(path):
    name = {".py": rb"ENGINE_VERSION" if path.name == "mAIO_engine.py" else rb"(?<![A-Z_])VERSION", ".html": rb"INTERFACE_VERSION"}.get(path.suffix.lower(), rb"VERSION")
    try: m = re.search(name + rb'\s*=\s*"(v[\d.]+)"', path.read_bytes())
    except OSError: return ""
    return m[1].decode() if m else str((declared(path) or {}).get("version", ""))

def program_files():
    paths = {k: part_path(k) for k in PARTS}
    return {"parts": [{"id": k, "name": name, "about": about, "path": str(paths[k]), "present": paths[k].is_file(), "version": part_version(paths[k])}
                      for k, (name, rel, about) in PARTS.items()],
            "internal": str(HOME / "internal") if (HOME / "internal").is_dir() else ""}

def replace_part(part, path):
    if MOVING: raise ValueError("A game is moving. Replace after it finishes.")
    src, target = Path(path.strip().strip('"')), part_path(part)
    if src.suffix.lower() != target.suffix.lower(): raise ValueError(f"Choose a {target.suffix} file.")
    try: data = src.read_bytes()
    except OSError: raise ValueError("That file couldn't be read.")
    check_part(part, data)
    rel = target.relative_to(HOME).as_posix()
    db["files_seen"] = [r for r in db.get("files_seen", []) if r != rel]  # putting it back is allowed
    apply_plan({"move": [], "remove": [], "files": {rel: data}}, BACKUPS / f"{VERSION}_{time.strftime('%Y%m%d-%H%M%S')}")
    return {}

def update_info(path):
    m = re.search(rb'VERSION[^=\n]*=\s*"(v[\d.]+)"', read_update(path)["files"][ENGINE_REL])
    return {"current": VERSION, "new": m[1].decode() if m else "unknown"}

def fetch_release():
    """Reads the latest GitHub release and saves its update zip, if it has one, into the versions folder."""
    def get(url, wait):
        with urlopen(Request(url, headers={"User-Agent": "mgl"}), timeout=wait) as r: return r.read()
    try:
        release = json.loads(get(RELEASES, 15))
        zips = [a for a in release["assets"] if a["name"].lower().endswith(".zip")]
        asset = next((a for a in zips if a["name"].lower().endswith("-update.zip")), None)
        full = next((a for a in zips if not a["name"].lower().endswith("-update.zip")), None)
        found = {"path": "", "tag": release.get("tag_name") or "", "date": (release.get("published_at") or "")[:10],
                 "notes": (release.get("body") or "").strip(),
                 "full": full and {"name": full["name"], "size": full["size"], "url": full["browser_download_url"]}}
        if not asset:
            if full: return found
            raise ValueError("The latest release has no zip attached.")
        target = VERSIONS / Path(asset["name"]).name
        digest = asset.get("digest") or ""
        good = lambda data: not digest.startswith("sha256:") or hashlib.sha256(data).hexdigest() == digest[7:]
        have = target.read_bytes() if target.is_file() else None
        if have is None or len(have) != asset["size"] or not good(have):
            data = get(asset["browser_download_url"], 60)
            if len(data) != asset["size"] or not good(data): raise ValueError("The download is damaged. Try again.")
            part = target.with_suffix(".part")
            part.write_bytes(data)
            try: read_update(str(part))
            except (ValueError, RuntimeError, NotImplementedError):
                part.unlink()
                raise ValueError("The zip in the latest release isn't a usable mgl update.")
            os.replace(part, target)
        return {**found, "path": str(target)}
    except HTTPError as e:
        if e.code == 404: raise ValueError("No releases have been published yet.")
        if e.code in (403, 429): raise ValueError("GitHub is limiting requests. Try again later.")
        raise ValueError(f"GitHub returned error {e.code}.")
    except (OSError, HTTPException, KeyError, TypeError): raise ValueError("Couldn't check online or save the download.")

def release_info(online, path, local, current):
    """What the latest release says about itself, and its full package if that is newer than this copy."""
    if not online: return {"tag": "", "date": "", "notes": "", "full": None}
    digits = re.search(r"\d+(?:\.\d+)+", online["tag"])
    tagged = tuple(map(int, digits[0].split("."))) if digits else ()
    mine = bool(path) and path == online["path"]  # the zip offered is the one from this release
    full = online["full"] if (mine and local > current) or tagged > current else None
    shown = mine or bool(full)
    return {"tag": online["tag"] if shown else "", "date": online["date"] if shown else "",
            "notes": online["notes"] if shown else "", "full": full}

def open_release(url):
    if not url.startswith("https://github.com/asdfroden/mgl/releases/"): raise ValueError("That isn't an mgl release.")
    webbrowser.open(url)
    return {}

def check_updates():
    """Fetches the latest release, then picks the newest zip in the versions folder by the version inside it."""
    VERSIONS.mkdir(exist_ok=True)
    online, problem = {}, ""
    try: online = fetch_release()
    except ValueError as e: problem = str(e)
    number = lambda v: tuple(map(int, v[1:].split(".")))
    newest = None
    for z in VERSIONS.glob("*.zip"):
        try:
            found = update_info(str(z))["new"]
            key = number(found)
        except (ValueError, RuntimeError, NotImplementedError): continue  # not a usable mgl zip
        if not newest or key > newest[0]: newest = (key, found, str(z))
    _, new, path = newest or (None, "", "")
    return {"current": VERSION, "new": new, "path": path, "folder": str(VERSIONS),
            "newer": bool(newest) and newest[0] > number(VERSION),
            "problem": problem, **release_info(online, path, newest[0] if newest else (), number(VERSION))}

def update_app(path):
    """Applies an update zip. Only files inside modules change; your library and art are never touched."""
    if MOVING: raise ValueError("A game is moving. Update after it finishes.")
    plan = read_update(path)
    apply_plan(plan, BACKUPS / VERSION)
    found = re.search(rb'VERSION[^=\n]*=\s*"(v[\d.]+)"', plan["files"][ENGINE_REL])
    db["applied"] = found[1].decode() if found else ""
    save()
    return {}

def integration(sid):
    """The integration module with this id, wherever its file is. None once the file is gone."""
    found = discover().get(("integration", sid))
    try: return load_file(found[0]) if found else None
    except Exception: return None  # a broken module must not stop mgl

def steam_module(): return integration("steam")

def steam_call(action, *args):
    module = steam_module()
    if not module: raise ValueError("Steam Integration is missing. Add it under Modules, Apps.")
    return getattr(module, action)(SimpleNamespace(**globals()), *args)

def save_ui(d):
    """Remembers how you left the settings: which parts are open and the order of the apps."""
    with LOCK:
        if isinstance(d.get("folds"), dict): db["folds"] = {str(k): bool(v) for k, v in d["folds"].items()}
        if isinstance(d.get("app_order"), list): db["app_order"] = [str(x) for x in d["app_order"]]
        save()
    return {}

def steam_app(folder):
    """Reads Steam's own manifest when the folder is inside a steamapps/common library."""
    if not api_on("steam"): return {}
    p = Path(folder.strip().strip('"'))
    if p.parent.name.lower() == "common" and p.parent.parent.name.lower() == "steamapps":
        for acf in p.parent.parent.glob("appmanifest_*.acf"):
            try: text = acf.read_text("utf-8", "replace")
            except OSError: continue
            f = dict(re.findall(r'"(appid|name|installdir)"\s+"([^"]*)"', text))
            if f.get("installdir", "").lower() == p.name.lower() and f.get("appid", "").isdigit():
                return {"appid": int(f["appid"]), "name": f.get("name", "")}
    return {}

def store_page(appid, name):
    slug = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")
    return f"https://store.steampowered.com/app/{int(appid)}/" + (slug + "/" if slug else "")

def fill_store_links():
    """Once only, so a link you clear later stays cleared."""
    if db.get("store_filled"): return
    for g in db["games"]:
        match = g.get("match") or {}
        appid = g.get("steam_appid") or (match.get("source") == "Steam" and match.get("id"))
        if appid and not g.get("store", "").strip(): g["store"] = store_page(appid, g["name"])
    db["store_filled"] = True
    save()

def add_steam_link(game):
    app = steam_app(game["folder"])
    if not app: return
    game["steam_appid"], game["service"] = app["appid"], "Steam"
    if not game.get("service_cmd"):
        game["service_cmd"], game["launch_mode"] = f"steam://rungameid/{app['appid']}", "service"
    if app["name"] and game["name"] == Path(game["folder"]).name: game["name"] = app["name"]
    if not game.get("store", "").strip(): game["store"] = store_page(app["appid"], game["name"])

def steam_link(gid):
    with LOCK:
        add_steam_link(find(gid))
        save()
    return {}

def set_key(name, key):
    if name not in KEY_NAMES: raise ValueError("That service takes no key.")
    if key.strip():
        db[name] = key.strip()
        if not api_on(name): api_toggle(name)
    else: db.pop(name, None)
    save()
    return {}

API = {"update": lambda d: update_app(d["path"]), "steam_app": lambda d: steam_app(d["folder"]), "steam_link": lambda d: steam_link(d["id"]),
       "service_key": lambda d: set_key(d["name"], d["key"]), "service_call": service_call, "services": lambda d: service_list(),
       "match_search": lambda d: match_search(d["q"], d.get("art", False), d.get("sid", "")),
       "check_updates": lambda d: check_updates(), "steam_sync": lambda d: steam_call("sync") if steam_module() else {"changed": False},
       "steam_state": lambda d: steam_call("state"), "steam_option": lambda d: steam_call("option", d["name"], d.get("appid")), "steam_move": lambda d: steam_call("move", d["id"]), "steam_apply": lambda d: steam_call("apply", d["yes"], d["no"]), "ui": lambda d: save_ui(d),
       "open_release": lambda d: open_release(d["url"]), "art_snapshot": lambda d: art_snapshot(d["id"]), "art_restore": lambda d: art_restore(d["id"]),
       "search_progress": lambda d: search_progress(d.get("sid", "")), "tool_file": lambda d: tool_file(d["id"], d["tool"]),
       "web_art": lambda d: web_art(d["id"], d["source"], d["ref"], d.get("missing", False), d.get("force", False)), "drop_art": lambda d: drop_art(d["id"]), "linked_art": lambda d: linked_art(d["id"]),
       "match_details": lambda d: match_details(d["source"], d["id"]), 
       "api_toggle": lambda d: api_toggle(d["name"]),
       "data": lambda d: {**db, "rawg": bool(db.get("rawg")), "sgdb": bool(db.get("sgdb")), "app_icon": icon_stamp(), "services": service_list(), **font_state()}, "pick": lambda d: pick(d["kind"]), "save": save_game,
       "info": lambda d: info(d["id"]), "launch": lambda d: launch(d["id"]),
       "move": lambda d: move(d["id"], d["dest"], d.get("keep", True)), "delete": lambda d: delete(d["id"]),
       "moveinfo": lambda d: move_info(d["id"]), "details": lambda d: details(d["id"]), "modules": lambda d: modules(),
       "program_files": lambda d: program_files(), "module_files": lambda d: module_files(), "replace_part": lambda d: replace_part(d["part"], d["path"]),
       "module_install": lambda d: install_module(d["id"], d["path"]),
       "disks": disks, "open_folder": lambda d: open_folder(d["id"]), "guess": lambda d: guess_exe(d["folder"]),
       "module_toggle": lambda d: toggle_module(d["id"]),
       "module_remove": lambda d: remove_module(d["id"]),
       "module_download": lambda d: download_module(d["id"]), "launcher_open": lambda d: open_launcher(d["id"]), "module_open": lambda d: open_module(d["id"]),
       "locate": lambda d: locate(d["name"]),
       "github": lambda d: github_info(d["link"]),
       "batch_scan": lambda d: batch_scan(d["folder"]), "title": lambda d: window_title(),
       "titlebar": lambda d: title_bar(d.get("bg"), d.get("text")),
       "texts": lambda d: texts(d.get("map")),
       "usage": lambda d: usage(), "clear_backups": lambda d: clear_backups(), "clear_assets": lambda d: clear_assets(),
       "rename_assets": lambda d: rename_assets(d["id"], d["name"]), "set_icon": lambda d: set_icon(d.get("images"), d.get("original")),
       "settings": settings, "restart": lambda d: restart(), "progress": lambda d: dict(PROGRESS),  "status": lambda d: {**running_ids(), "offline": offline_games()},
       "tool": lambda d: run_tool(d["id"], d["tool"]),
       "meta": meta, "reset_icon": lambda d: reset_icon(d["id"]), "update_info": lambda d: update_info(d["path"]), "add_font": add_font, "remove_font": lambda d: remove_font(d["name"]), "manual_download": lambda d: manual_download(d["id"]), "manual": lambda d: open_manual(d["id"]), "crop_logo": lambda d: crop_logo(d["id"], d.get("data", "")),
       "open_link": lambda d: open_link(d["link"], d.get("title", ""), d.get("framed", True), d.get("browser", False)),
       "viewer_open": lambda d: viewer_open(d["seq"], d["address"], d.get("title", ""), d["rect"], d.get("bg")),
       "viewer_move": lambda d: place(d["rect"]), "viewer_back": lambda d: viewer_back(),
       "viewer_close": lambda d: viewer_close(d["seq"])}
TYPES = {".pdf": "application/pdf", ".txt": "text/plain; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".webp": "image/webp", ".gif": "image/gif", ".ico": "image/x-icon", ".bmp": "image/bmp"}

def restart():
    if MOVING: raise ValueError("A game is moving. Restart after it finishes.")
    def stop():
        global AGAIN
        AGAIN = True
        HTTPD.shutdown()
    close_viewer()
    threading.Timer(0.3, stop).start()  # let this reply reach the page first
    return {}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, body, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def local(self):  # blocks other websites from reaching the helper
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if not self.local(): return self.send(403, b"")
        if url.path == "/":
            page = interface_file()
            html = (page.read_text("utf-8-sig") if page else "<p>mgl has no interface. Put web_nexus.html back in modules/interface.</p>").replace("__TOKEN__", TOKEN).replace("__SERVER__", VERSION).replace("__ENGINE__", ENGINE_VERSION).replace("__RELEASED__", RELEASED)
            return self.send(200, html.encode(), "text/html; charset=utf-8")
        if url.path == "/file" and q.get("t") == TOKEN:
            try:
                g = find(q["id"])
                name = g["logo_crop"]["from"] if q["slot"] == "logo_full" else g["art"][q["slot"]]
                f = gdir(q["id"]) / name  # absolute paths win
                return self.send(200, f.read_bytes(), TYPES[f.suffix.lower()])
            except (KeyError, ValueError, OSError): pass
        if url.path == "/view":  # the key is random and only handed to mgl's own page or viewer
            try:
                f = VIEWS[q["k"]]
                return self.send(200, f.read_bytes(), TYPES[f.suffix.lower()])
            except (KeyError, OSError): pass
        if url.path == "/font" and q.get("t") == TOKEN and q.get("name") in {x["file"] for faces in font_faces().values() for x in faces}:
            f = FONT_DIR / q["name"]
            return self.send(200, f.read_bytes(), FONT_TYPES[f.suffix.lower()])
        if url.path == "/appicon" and q.get("t") == TOKEN and ICON_PNG.is_file():
            return self.send(200, ICON_PNG.read_bytes(), "image/png")
        if url.path == "/service.js" and q.get("t") == TOKEN:
            module = services().get(q.get("name"))
            body = getattr(module, "SCRIPT", "").encode()
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if url.path == "/launchericon" and q.get("t") == TOKEN:
            try:
                png = launcher_icon(launcher(q["id"])["path"])
                if png: return self.send(200, png, "image/png")
            except (KeyError, ValueError, OSError): pass
        self.send(404, b"")

    def do_POST(self):
        if not self.local() or self.headers.get("X-Token") != TOKEN:
            return self.send(403, b'{"error":"Reload the page."}')
        try:
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            self.send(200, json.dumps(API[self.path.removeprefix("/api/")](d)).encode())
        except Exception as e:
            self.send(400, json.dumps({"error": str(e)}).encode())

class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"  # prevents two copies on Windows

migrate_folders()
finish_update()
fill_store_links()
fill_exe_icons()
if db.pop("keys", None): save()

if __name__ == "__main__":
    RESTART.unlink(missing_ok=True)
    for attempt in range(40 if "--restart" in sys.argv else 1, 0, -1):
        try: server = Server(("127.0.0.1", PORT), Handler); break
        except OSError:
            if attempt == 1: sys.exit(f"Port {PORT} is busy. Is mgl already running?")
            time.sleep(0.25)
    HTTPD = server
    BUSY.unlink(missing_ok=True)
    for key in ("igdb_id", "igdb_secret"): db["settings"].pop(key, None)  # no longer used
    detect_services()
    save()
    url = f"http://127.0.0.1:{PORT}/"
    print(f"mgl running at {url}\nPress Ctrl+C to quit (not during a move).")
    if "--no-browser" not in sys.argv: webbrowser.open(url)
    server.serve_forever()
    server.server_close()
    if AGAIN:
        if os.environ.get("MAIO_SUPERVISED"): RESTART.touch()  # the tray or debug.bat starts it again
        else: subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--no-browser", "--restart"])
