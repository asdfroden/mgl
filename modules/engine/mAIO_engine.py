"""mgl local helper: serves web_nexus.html and does what a browser can't."""
from concurrent.futures import ThreadPoolExecutor
import atexit, mmap, base64, configparser, errno, hashlib, html, io, json, os, re, shlex, secrets, shutil, stat, struct, subprocess, sys, tempfile, threading, time, uuid, webbrowser, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, urlencode, quote, unquote
from urllib.request import Request, urlopen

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
HTTPD, AGAIN = None, False
PORT, TOKEN = 8777, secrets.token_urlsafe(24)
IMG = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".bmp")
META = ("dir", "genre", "logo_crop", "used_rawg", "used_steam", "used_ea", "steam_appid", "logo_size", "logo_shadow", "shadow_opacity", "shadow_glow", "match", "description", "developer", "publisher", "released", "extra", "color", "order", "logo_pos", "service", "tools", "launch_mode", "service_cmd", "last_played", "link", "sort_name", "releases", "rich", "region", "platform", "collection", "store", "store_status", "mods", "asset_name", "icon_checked")
VERSION, PROGRESS, SEEN = "v0.0.404", {}, set()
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
    return {"app_icon": icon_stamp(), "fonts": font_list()}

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

def font_list():
    return sorted(f.name for f in FONT_DIR.iterdir() if f.suffix.lower() in FONT_TYPES) if FONT_DIR.is_dir() else []

def add_font(d):
    """Installs a font from a direct link, or from a local file the page sends."""
    link = d.get("link", "").strip()
    if link:
        if not link.lower().startswith(("http://", "https://")): raise ValueError("Enter a link that starts with https://")
        try:
            with urlopen(Request(link, headers={"User-Agent": "Mozilla/5.0 mgl"}), timeout=30) as r:
                named = r.headers.get_filename() or unquote(Path(urlparse(r.geturl()).path).name)
                data = r.read(30_000_001)
        except (OSError, ValueError): raise ValueError("Couldn't download that font. Check the link.")
    else: named, data = d["name"], base64.b64decode(d["data"])
    ext = {b"OTTO": ".otf", b"wOFF": ".woff", b"wOF2": ".woff2", b"true": ".ttf", b"\0\1\0\0": ".ttf"}.get(data[:4])
    if not ext or len(data) > 30_000_000: raise ValueError("That isn't a font file. Use a TTF, OTF, WOFF or WOFF2 up to 30 MB.")
    name = (re.sub(r"[^\w .()-]+", "_", Path(named).stem)[:60].strip(" .") or "font") + ext
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    (FONT_DIR / name).write_bytes(data)
    return {"name": name, "fonts": font_list()}

def remove_font(name):
    if name in font_list(): (FONT_DIR / name).unlink()
    return {"fonts": font_list()}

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
    return {"module": module_on("game_mover"), "link": link, "steam": steam,
            "folders": [f for f in library_folders() if os.path.isdir(f) and Path(f).resolve() != folder.parent]}

def module_exe(mid): return MODULE_DIR / mid / MODULES[mid]["exe"]

def module_on(mid): return module_exe(mid).is_file() and mid not in db.get("disabled", [])

def toggle_module(mid):
    MODULES[mid]  # unknown ids fail here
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
    if name not in ("steam", "epic", "gog", "ubisoft", "ea", "battlenet", "sgdb", "rawg"): raise ValueError("Unknown service.")
    with LOCK:
        db["apis_off"] = sorted(set(db.get("apis_off", [])) ^ {name})
        save()
    return db["apis_off"]

def rawg(path, **params):
    if not api_on("rawg"): raise ValueError("RAWG is disabled.")
    return fetch(f"https://api.rawg.io/api/{path}?" + urlencode({"key": db.get("rawg", ""), **params}))

# EA has no public API, so this reads the game pages on ea.com
EA_LINK = re.compile(r"(?:https?://)?(?:www\.)?ea\.com(?:/[a-z]{2}(?:-[a-z]{2,4})?)?/games/([a-z0-9-]+)/([a-z0-9-]+)(?:[/?#]\S*)?", re.I)
plain_name = lambda s: "".join(c for c in s.lower() if c.isalnum())

def ea_get(url, limit=6_000_000):
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0 mgl", "Accept-Language": "en-US,en"}), timeout=12) as r:
        host = urlparse(r.geturl()).hostname or ""
        if host != "ea.com" and not host.endswith(".ea.com"): raise OSError("left ea.com")
        return r.read(limit)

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

def ea_page(link):
    if not api_on("ea"): raise ValueError("EA App Web Assets is disabled.")
    m = EA_LINK.fullmatch(link.strip())
    if not m: raise ValueError("Enter a game page link like https://www.ea.com/games/it-takes-two/it-takes-two")
    base = f"https://www.ea.com/games/{m[1].lower()}/{m[2].lower()}"
    for url in (base + "/buy", base):  # the buy page lists publisher and release date
        try: page = ea_parse(ea_get(url).decode("utf-8", "replace"))
        except OSError: continue
        if page["name"]: return {**page, "link": base}
    raise ValueError("Couldn't read that page on ea.com. Check the link and your connection.")

def ea_find(q, tried=lambda done, total: None):
    """EA has no search to ask, so this tries the addresses a game of this name would have."""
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
        try: page = ea_parse(ea_get(base).decode("utf-8", "replace"))
        except OSError: return None
        return {**page, "link": base} if plain_name(page["name"]) == plain_name(q) else None
    with ThreadPoolExecutor(6) as pool:
        return next((x for x in pool.map(attempt, pairs) if x), None)

# Ubisoft and Blizzard have no search to ask, so these read a page link you paste
PAGES = {"Ubisoft": ("ubisoft", "ubi", ("ubisoft.com", "ubi.com")), "Battle.net": ("battlenet", "bnet", ("battle.net", "blizzard.com"))}

def on_host(url, hosts):
    u = urlparse(url)
    return u.scheme == "https" and any(u.hostname == h or (u.hostname or "").endswith("." + h) for h in hosts)

def web_get(url, limit=30_000_000):
    if not url.startswith("https://"): raise OSError("not https")
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0 mgl", "Accept-Language": "en-US,en"}), timeout=15) as r:
        return r.read(limit)

def web_page(source, link):
    hosts = PAGES[source][2]
    if not on_host(link, hosts): raise ValueError(f"Paste a {hosts[-1]} page link.")
    try: page = ea_parse(web_get(link, 6_000_000).decode("utf-8", "replace"))
    except OSError: raise ValueError("That page couldn't be read. The site may block apps.")
    if not page["name"] or not page["art"]: raise ValueError("That page has no artwork mgl can read.")
    return page

def epic_images(offer):
    by = {i.get("type"): i.get("url") for i in offer.get("keyImages") or []}
    first = lambda *types: next((by[t] for t in types if by.get(t)), "")
    wide = first("DieselStoreFrontWide", "OfferImageWide", "DieselGameBox")
    return {"cover": first("DieselGameBoxTall", "OfferImageTall", "DieselStoreFrontTall"), "wide": wide,
            "background": wide, "logo": first("DieselGameBoxLogo", "ProductLogo")}

def web_art(gid, source, ref, missing=False):
    if source == "Steam": return steam_art(gid, ref, False, missing)
    if source == "EA": return ea_art(gid, ref, False, missing)
    api, tag = PAGES[source][:2] if source in PAGES else {"GOG": ("gog", "gog"), "Epic": ("epic", "epic")}[source]
    if not api_on(api): raise ValueError(source + " Web Assets is disabled.")
    if gid in MOVING: raise ValueError("This game is being moved.")
    if source == "GOG":
        x = fetch(f"https://api.gog.com/v2/games/{int(ref)}").get("_links", {})
        href = lambda k: (x.get(k) or {}).get("href", "")
        links = {"cover": href("boxArtImage"), "background": href("galaxyBackgroundImage") or href("backgroundImage"), "wide": href("logo")}
    elif source == "Epic":
        links = epic_images(fetch("https://api.egdata.app/offers/" + quote(str(ref), safe="")))
    else:
        art = web_page(source, str(ref))["art"]
        links = {"background": art, "wide": art}
    key = hashlib.sha1(str(ref).encode()).hexdigest()[:10]
    return save_art(gid, f"{tag}_{key}", {k: v for k, v in links.items() if v}, web_get, False, missing)

SEARCHES = {}  # searches in flight, so the page can show what each source is doing

def match_search(q, art=False, sid=""):
    """Asks every source at once. Results keep a fixed order, whichever answers first."""
    q = q.strip()
    linked = bool(EA_LINK.fullmatch(q))
    by_name = not linked and "://" not in q
    jobs, progress = [], {}
    row = lambda source, mid, name, image="", year="": {"source": source, "id": mid, "name": name, "image": image or "", "year": year}
    def job(source, label, note, run):
        progress[label] = {"state": "busy", "note": note, "count": 0}
        jobs.append((source, label, run))
    def page(source): return [row(source, q, web_page(source, q)["name"])]
    def gog():
        url = "https://catalog.gog.com/v1/catalog?" + urlencode({"query": "like:" + q, "limit": 6, "productType": "in:game,pack"})
        return [row("GOG", x["id"], x["title"], x.get("coverHorizontal")) for x in fetch(url).get("products", [])]
    def epic():
        url = "https://api.egdata.app/v1/search?" + urlencode({"title": q, "offerType": "BASE_GAME", "limit": 6, "fields": "card"})
        return [row("Epic", x["id"], x["title"], epic_images(x).get("wide")) for x in fetch(url).get("data", [])]
    def ea():
        def tried(done, total): progress["EA"]["note"] = f"Checked {done} of {total} likely page addresses"
        x = ea_page(q) if linked else ea_find(q, tried)
        if not x: return []
        return [row("EA", x["link"], x["name"], x["art"] + ("&" if "?" in x["art"] else "?") + "w=160" if x["art"] else "")]
    def steam():
        url = "https://store.steampowered.com/api/storesearch/?" + urlencode({"term": q, "cc": "us", "l": "english"})
        return [row("Steam", x["id"], x["name"], x.get("tiny_image")) for x in fetch(url).get("items", [])[:8]]
    def from_rawg():
        return [row("RAWG", x["id"], x["name"], x.get("background_image"), (x.get("released") or "")[:4])
                for x in rawg("games", search=q, page_size=8).get("results", [])]
    if art:
        for source, (api, _, hosts) in PAGES.items():
            if api_on(api) and on_host(q, hosts): job(source, source, "Reading the page you linked", lambda s=source: page(s))
        if by_name and api_on("gog"): job("GOG", "GOG", "Searching the GOG catalog", gog)
        if by_name and api_on("epic"): job("Epic", "Epic", "Searching egdata.app", epic)
    if api_on("ea"): job("EA", "EA", "Reading the page you linked" if linked else "Looking for the game's page on ea.com", ea)
    if by_name and api_on("steam"): job("Steam", "Steam", "Searching the Steam store", steam)
    if by_name and not art and db.get("rawg") and api_on("rawg"): job("RAWG", "RAWG", "Searching rawg.io", from_rawg)

    def attempt(item):
        source, label, run = item
        try:
            found = run()
            progress[label] = {"state": "done", "note": "", "count": len(found)}
            return found, ""
        except ValueError as e:
            progress[label] = {"state": "failed", "note": "", "count": 0}
            return [], f"{source}: {e}"
    if sid: SEARCHES[sid] = progress
    try:
        with ThreadPoolExecutor(max(len(jobs), 1)) as pool: done = list(pool.map(attempt, jobs))
    finally: SEARCHES.pop(sid, None)
    return {"results": [r for found, _ in done for r in found], "errors": [error for _, error in done if error]}

def search_progress(sid):
    return {name: dict(step) for name, step in list(SEARCHES.get(sid, {}).items())}

def match_details(source, mid):
    if source == "EA":
        x = ea_page(str(mid))
        return {k: x[k] for k in ("description", "developer", "publisher", "genre", "releases")}
    if source == "Steam":
        if not api_on("steam"): raise ValueError("Steam Web Assets is disabled.")
        x = fetch("https://store.steampowered.com/api/appdetails?" + urlencode({"appids": int(mid), "l": "english"}))[str(int(mid))]
        if not x.get("success"): raise ValueError("Steam has no details for this game.")
        x = x["data"]
        date = x.get("release_date", {})
        return {"description": html.unescape(x.get("short_description", "")),
                "developer": "\n".join(x.get("developers", [])), "publisher": "\n".join(x.get("publishers", [])),
                "genre": "\n".join(c["description"] for c in x.get("genres", [])),
                "releases": [] if date.get("coming_soon") or not date.get("date") else [{"date": date["date"], "region": "", "platform": "PC"}]}
    if source != "RAWG": raise ValueError("This source is no longer supported. Search again and pick another match.")
    x, dates = rawg(f"games/{int(mid)}"), {}
    for p in x.get("platforms") or []:
        day = p.get("released_at") or x.get("released")
        if day: dates.setdefault(day, []).append(p["platform"]["name"])
    names = lambda key: [c["name"] for c in x.get(key) or []]
    return {"description": x.get("description_raw", ""), "developer": "\n".join(names("developers")),
            "publisher": "\n".join(names("publishers")), "genre": "\n".join(names("genres")),
            "releases": [{"date": d, "region": "", "platform": ", ".join(p)} for d, p in sorted(dates.items())]}

def steam_art(gid, appid, force=False, missing=False):
    """Downloads Steam's artwork into empty slots, replacing only art an earlier match downloaded."""
    g, appid, got = find(gid), int(appid), {}
    if appid and not api_on("steam"): raise ValueError("Steam Web Assets is disabled.")
    if gid in MOVING: raise ValueError("This game is being moved.")
    ours = art_rule(g, force, missing)
    if appid:
        base = f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/"
        links = {"cover": base + "library_600x900_2x.jpg", "background": base + "library_hero.jpg",
                 "logo": base + "logo.png", "wide": base + "header.jpg"}
        try: links["wide"] = fetch("https://store.steampowered.com/api/appdetails?" + urlencode({"appids": appid}))[str(appid)]["data"]["header_image"]
        except (ValueError, KeyError): pass
        for slot, link in links.items():
            if not ours(slot): continue
            try:
                with urlopen(Request(link, headers={"User-Agent": "mgl"}), timeout=20) as r: data = r.read()
            except OSError: continue
            name = f"steam_{appid}_{slot}" + (".png" if slot == "logo" else ".jpg")
            (gdir(gid)).mkdir(parents=True, exist_ok=True)
            (gdir(gid) / name).write_bytes(data)
            got[slot] = name
    return keep_art(gid, got, force, missing)

def ea_art(gid, link, force=False, missing=False):
    """Same rules as Steam. The cover is cut from the key art, since EA's pages have no box art of a set shape."""
    g, got = find(gid), {}
    if gid in MOVING: raise ValueError("This game is being moved.")
    page, ours = ea_page(link), art_rule(g, force, missing)
    links, art = {}, page["art"].split("?")[0]
    if art:
        crop = "?im=AspectCrop=({},{}),xPosition=0.5,yPosition=0.5&w={}"
        links = {"cover": art + crop.format(2, 3, 600), "background": art, "wide": art + crop.format(92, 43, 920)}
    if page["logo"]: links["logo"] = page["logo"].split("?")[0]
    return save_art(gid, "ea_" + plain_name(page["link"].rsplit("/", 1)[1])[:40], links, ea_get, force, missing)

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

KINDS = {"cover": "grids/game/{}?dimensions=600x900", "wide": "grids/game/{}?dimensions=460x215,920x430",
         "background": "heroes/game/{}", "logo": "logos/game/{}", "icon": "icons/game/{}"}

def sgdb(path):
    if not api_on("sgdb"): raise ValueError("SteamGridDB is disabled.")
    if not db.get("sgdb"): raise ValueError("Add your SteamGridDB key in Global Settings, Modules.")
    return fetch("https://www.steamgriddb.com/api/v2/" + path, headers={"Authorization": "Bearer " + db["sgdb"]}).get("data", [])

def sgdb_pick(gid, slot, link):
    find(gid)
    url = urlparse(link)
    ext = Path(url.path).suffix.lower()
    if slot not in KINDS or url.scheme != "https" or not (url.hostname or "").endswith(".steamgriddb.com") or ext not in IMG:
        raise ValueError("That image can't be used.")
    try:
        with urlopen(Request(link, headers={"User-Agent": "mgl"}), timeout=30) as r: data = r.read()
    except OSError: raise ValueError("Couldn't download that image.")
    with LOCK:
        g = find(gid)
        if gid in MOVING: raise ValueError("This game is being moved.")
        name, old = f"sgdb_{slot}_{hashlib.sha1(data).hexdigest()[:10]}{ext}", g["art"].get(slot, "")
        (gdir(gid)).mkdir(parents=True, exist_ok=True)
        (gdir(gid) / name).write_bytes(data)
        if old and old != name and not Path(old).is_absolute(): (gdir(gid) / old).unlink(missing_ok=True)
        g["art"][slot] = name
        save()
    return {}

def set_sgdb(key):
    if key.strip():
        db["sgdb"] = key.strip()
        if not api_on("sgdb"): api_toggle("sgdb")
    else: db.pop("sgdb", None)
    save()
    return {}

# the program's two files: {part: (label, path under HOME, about)}
PARTS = {"engine": ("Engine", "modules/engine/mAIO_engine.py", "Runs mgl: your library, launching and moving games."),
         "web": ("Interface", "modules/web/web_nexus.html", "Everything you see in the mgl window.")}

def check_part(part, data):
    """Refuses a file that would stop mgl from starting or showing."""
    label, rel, _ = PARTS[part]
    try:
        text = data.decode("utf-8-sig")
        if part == "engine":
            compile(data, "mAIO_engine.py", "exec")
            if "class Handler(" not in text or "class Server(" not in text: raise ValueError
        elif "__TOKEN__" not in text: raise ValueError
    except (ValueError, SyntaxError): raise ValueError(f"That file isn't a working mgl {label.lower()}.")

def write_parts(files, backup):
    """Backs up each file, then replaces it."""
    for part, data in files.items():
        target = HOME / PARTS[part][1]
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file():
            backup.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, backup / target.name)
        target.write_bytes(data)

def program_files():
    return {"parts": [{"id": k, "name": name, "about": about, "path": str(HOME / rel), "present": (HOME / rel).is_file()}
                      for k, (name, rel, about) in PARTS.items()],
            "internal": str(HOME / "internal") if (HOME / "internal").is_dir() else ""}

def replace_part(part, path):
    if MOVING: raise ValueError("A game is moving. Replace after it finishes.")
    src = Path(path.strip().strip('"'))
    if src.suffix.lower() != Path(PARTS[part][1]).suffix: raise ValueError(f"Choose {Path(PARTS[part][1]).name}.")
    try: data = src.read_bytes()
    except OSError: raise ValueError("That file couldn't be read.")
    check_part(part, data)
    write_parts({part: data}, HOME / "backup" / f"{VERSION}_{time.strftime('%Y%m%d-%H%M%S')}")
    return {}

def read_update(path):
    """The two program files inside an update zip, checked."""
    try:
        with zipfile.ZipFile(path.strip().strip('"')) as z:
            names, main = z.namelist(), PARTS["engine"][1]
            found = min((n for n in names if n == main or n.endswith("/" + main)), key=len, default=None)
            base = found[:-len(main)] if found else ""
            if not found or any(base + rel not in names for _, rel, _ in PARTS.values()): raise ValueError("That zip isn't an mgl update.")
            files = {part: z.read(base + rel) for part, (_, rel, _) in PARTS.items()}
    except (OSError, zipfile.BadZipFile): raise ValueError("That zip couldn't be read.")
    for part, data in files.items(): check_part(part, data)  # check both before writing either
    return files

def update_info(path):
    m = re.search(rb'VERSION[^=\n]*=\s*"(v[\d.]+)"', read_update(path)["engine"])
    return {"current": VERSION, "new": m[1].decode() if m else "unknown"}

def check_updates():
    """The newest update zip in the versions folder, judged by the version inside it, not its file name."""
    VERSIONS.mkdir(exist_ok=True)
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
            "newer": bool(newest) and newest[0] > number(VERSION)}

def update_app(path):
    """Replaces only the program files. Library data, art and other modules are never touched."""
    if MOVING: raise ValueError("A game is moving. Update after it finishes.")
    write_parts(read_update(path), HOME / "backup" / VERSION)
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

def set_rawg(key):
    if key.strip():
        db["rawg"] = key.strip()
        if not api_on("rawg"): api_toggle("rawg")
    else: db.pop("rawg", None)
    save()
    return {}

API = {"update": lambda d: update_app(d["path"]), "steam_app": lambda d: steam_app(d["folder"]), "steam_link": lambda d: steam_link(d["id"]),
       "sgdb_key": lambda d: set_sgdb(d["key"]), "sgdb_search": lambda d: sgdb("search/autocomplete/" + quote(d["q"], safe="")),
       "sgdb_images": lambda d: sgdb(KINDS[d["slot"]].format(int(d["game"]))), "sgdb_pick": lambda d: sgdb_pick(d["id"], d["slot"], d["url"]),
       "steam_art": lambda d: steam_art(d["id"], d["appid"], d.get("force", False), d.get("missing", False)), "match_search": lambda d: match_search(d["q"], d.get("art", False), d.get("sid", "")),
       "check_updates": lambda d: check_updates(), "art_snapshot": lambda d: art_snapshot(d["id"]), "art_restore": lambda d: art_restore(d["id"]),
       "search_progress": lambda d: search_progress(d.get("sid", "")), "tool_file": lambda d: tool_file(d["id"], d["tool"]),
       "web_art": lambda d: web_art(d["id"], d["source"], d["ref"], d.get("missing", False)),
       "ea_art": lambda d: ea_art(d["id"], d["link"], d.get("force", False), d.get("missing", False)), "match_details": lambda d: match_details(d["source"], d["id"]), "rawg_key": lambda d: set_rawg(d["key"]),
       "api_toggle": lambda d: api_toggle(d["name"]),
       "data": lambda d: {**db, "rawg": bool(db.get("rawg")), "sgdb": bool(db.get("sgdb")), "app_icon": icon_stamp()}, "pick": lambda d: pick(d["kind"]), "save": save_game,
       "info": lambda d: info(d["id"]), "launch": lambda d: launch(d["id"]),
       "move": lambda d: move(d["id"], d["dest"], d.get("keep", True)), "delete": lambda d: delete(d["id"]),
       "moveinfo": lambda d: move_info(d["id"]), "details": lambda d: details(d["id"]), "modules": lambda d: modules(),
       "program_files": lambda d: program_files(), "replace_part": lambda d: replace_part(d["part"], d["path"]),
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
            html = (HOME / PARTS["web"][1]).read_text("utf-8").replace("__TOKEN__", TOKEN).replace("__SERVER__", VERSION)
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
        if url.path == "/font" and q.get("t") == TOKEN and q.get("name") in font_list():
            f = FONT_DIR / q["name"]
            return self.send(200, f.read_bytes(), FONT_TYPES[f.suffix.lower()])
        if url.path == "/appicon" and q.get("t") == TOKEN and ICON_PNG.is_file():
            return self.send(200, ICON_PNG.read_bytes(), "image/png")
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
