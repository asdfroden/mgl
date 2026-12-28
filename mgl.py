"""mgl.exe: opens a window and runs the code in the modules folder, so zip updates still work."""
import os, sys, threading, traceback, importlib.util
from pathlib import Path
import webview

HOME = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
os.environ["MGL_HOME"] = str(HOME)
sys.dont_write_bytecode = True
FILTERS = {"shortcut": "Shortcuts (*.lnk;*.url;*.desktop)", "exe": "Programs (*.exe;*.bat;*.lnk)",
           "module": "Programs (*.exe)", "engine": "Python (*.py)", "web": "Web page (*.html)", "zip": "Zip files (*.zip)",
           "image": "Images (*.png;*.jpg;*.jpeg;*.webp;*.gif;*.ico;*.bmp)",
           "manual": "Manuals (*.pdf;*.epub;*.mobi;*.azw3;*.djvu;*.cbz;*.cbr;*.txt;*.md;*.rtf;*.doc;*.docx;*.odt;*.png;*.jpg;*.jpeg;*.webp)"}
window = app = server = None
closing = False

def pick(kind):
    if kind == "folder": got = window.create_file_dialog(webview.FOLDER_DIALOG)
    else:
        types = (FILTERS[kind], "All files (*.*)") if os.name == "nt" or kind != "exe" else ("All files (*.*)",)
        got = window.create_file_dialog(webview.OPEN_DIALOG, file_types=types)
    return (got if isinstance(got, str) else got[0]) if got else ""

def load():
    """Reads modules/engine/mAIO_engine.py fresh, so Restart picks up an update."""
    global app, server
    spec = importlib.util.spec_from_file_location("maio", HOME / "modules" / "engine" / "mAIO_engine.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    app.PICKER = pick
    server = app.HTTPD = app.Server(("127.0.0.1", app.PORT), app.Handler)
    app.BUSY.unlink(missing_ok=True)
    app.save()

def serve():
    while True:
        server.serve_forever()
        server.server_close()
        if closing or not app.AGAIN: return
        try: load()  # the page notices the new server and reloads itself
        except Exception: return fail()

def fail():
    (HOME / "mgl.log").write_text(traceback.format_exc(), "utf-8")
    message = "mgl couldn't start. It may already be running. Details are in mgl.log."
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, message, "mgl", 0x10)
    else: print(message, file=sys.stderr)

def shown():
    # games started from here must not inherit the exe's private DLL folder
    if os.name == "nt" and getattr(sys, "frozen", False):
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)

if __name__ == "__main__":
    try: load()
    except Exception:
        fail()
        sys.exit(1)
    threading.Thread(target=serve, daemon=True).start()
    window = webview.create_window("mgl", f"http://127.0.0.1:{app.PORT}/", width=1280, height=820, min_size=(700, 500), text_select=True)
    window.events.closing += lambda: not app.MOVING  # can't close while a game is moving
    window.events.shown += shown
    webview.start()
    closing = True
    server.shutdown()
