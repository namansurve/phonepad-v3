"""
PhonePad desktop app (Windows).

Runs the PhonePad server in the background, shows a tray icon, and opens the
control room in its own Edge app window (an isolated profile, no address bar).
Closing the window keeps PhonePad running in the tray; Quit in the tray stops it.

Runs as a normal user, never as administrator.
"""

import asyncio
import ctypes
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import webbrowser
from logging.handlers import RotatingFileHandler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if not getattr(sys, "frozen", False):
    sys.path.insert(0, ROOT)          # running from source: find server.py
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import server                          # noqa: E402
import updater                         # noqa: E402
from aiohttp import web                # noqa: E402

FROZEN = getattr(sys, "frozen", False)
INSTALL_DIR = os.path.dirname(sys.executable) if FROZEN else ROOT
RESOURCES = getattr(sys, "_MEIPASS", os.path.join(ROOT, "desktop"))
DRIVER_EXE = os.path.join(INSTALL_DIR, "driver", "ViGEmBus_1.22.0_x64_x86_arm64.exe")
DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "PhonePad")
SETTINGS = os.path.join(DATA_DIR, "settings.json")
MUTEX_NAME = "PhonePadSingleInstance"   # the installer checks this name too (AppMutex)

log = logging.getLogger("phonepad")


# ---------------------------------------------------------------------------
# Small Windows helpers
# ---------------------------------------------------------------------------
def already_running():
    """Hold a named mutex for the app's lifetime. True if another PhonePad holds it."""
    if os.name != "nt":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    already_running.handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def release_mutex():
    """Let the installer see PhonePad as closed (used right before an update)."""
    handle = getattr(already_running, "handle", None)
    if os.name == "nt" and handle:
        ctypes.windll.kernel32.CloseHandle(handle)
        already_running.handle = None


def message_box(text, title="PhonePad"):
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)  # MB_ICONINFORMATION
    else:
        print(f"{title}: {text}")


def find_edge():
    candidates = [shutil.which("msedge")]
    for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            candidates.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
    return next((c for c in candidates if c and os.path.isfile(c)), None)


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except OSError:
        log.exception("could not save settings")


# ---------------------------------------------------------------------------
# The app
# ---------------------------------------------------------------------------
class DesktopApp:
    def __init__(self):
        self.settings = load_settings()
        self.loop = asyncio.new_event_loop()
        self.runner = None
        self.icon = None
        mode = self.settings.get("mode", "xbox")
        if mode not in ("xbox", "keyboard"):
            mode = "xbox"
        port = server.free_port(8765)
        hooks = dict(on_install_driver=self.install_driver, on_update=self.start_update)
        try:
            self.pp = server.PhonePad(mode, port, server.lan_ips(), **hooks)
        except server.BackendUnavailable:
            log.exception("xbox mode unavailable, starting in keyboard mode")
            self.pp = server.PhonePad("keyboard", port, server.lan_ips(), **hooks)
        self.updater = updater.Updater(self.pp, server.REPO, server.VERSION, DATA_DIR,
                                       on_found=self.update_found, before_install=self.before_update)
        self.updater.cleanup_old()
        log.info("PhonePad %s on port %s, mode %s, driver ok: %s",
                 server.VERSION, port, self.pp.backend.name, self.pp.driver_ok)

    # ----- server thread -----
    def start_server(self):
        ready = threading.Event()

        def run():
            asyncio.set_event_loop(self.loop)

            async def start():
                self.runner = web.AppRunner(server.build_app(self.pp))
                await self.runner.setup()
                await web.TCPSite(self.runner, "0.0.0.0", self.pp.port).start()
                ready.set()

            self.loop.run_until_complete(start())
            self.loop.run_forever()

        threading.Thread(target=run, name="phonepad-server", daemon=True).start()
        if not ready.wait(10):
            raise RuntimeError("PhonePad's server did not start")

    def stop_server(self):
        async def stop():
            if self.runner:
                await self.runner.cleanup()   # closes phone connections, releases controllers
        try:
            asyncio.run_coroutine_threadsafe(stop(), self.loop).result(5)
        except Exception:
            log.exception("error while stopping")
        self.loop.call_soon_threadsafe(self.loop.stop)

    def on_loop(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    # ----- actions -----
    def open_control_room(self, *_):
        url = self.pp.host_url()
        edge = find_edge()
        if edge:
            profile = os.path.join(DATA_DIR, "control-room-profile")  # isolated: no extensions, no history mixing
            subprocess.Popen([edge, f"--app={url}", f"--user-data-dir={profile}",
                              "--window-size=980,640", "--no-first-run", "--no-default-browser-check",
                              "--disable-extensions", "--disable-sync"])
        else:
            webbrowser.open(url)

    def install_driver(self):
        if os.name == "nt" and os.path.isfile(DRIVER_EXE):
            os.startfile(DRIVER_EXE)  # Windows asks for permission (UAC) because the driver needs admin
        else:
            webbrowser.open(server.DRIVER_PAGE)

    def set_mode(self, mode):
        def apply(*_):
            try:
                self.on_loop(self.pp.set_mode(mode)).result(5)
                self.settings["mode"] = mode
                save_settings(self.settings)
            except server.BackendUnavailable as e:
                message_box(str(e))
            self.refresh_menu()
        return apply

    def toggle_lock(self, *_):
        async def flip():
            self.pp.lock(not self.pp.room.locked)
        self.on_loop(flip()).result(5)   # change room state on the server's own thread
        self.refresh_menu()

    # ----- updates -----
    def update_found(self, version):
        self.refresh_menu()
        if self.icon:
            try:
                self.icon.notify(f"PhonePad {version} is available. Open the control room to update.", "PhonePad")
            except Exception:
                pass

    def start_update(self):
        self.updater.install_async()

    def before_update(self):
        # Called right before the verified installer starts. Release the mutex so setup
        # sees PhonePad as closing, then quit; setup restarts PhonePad when it is done.
        release_mutex()
        threading.Timer(1.5, self.quit).start()

    def update_from_tray(self, *_):
        if self.pp.update and self.pp.update.get("state") in ("available", "later", "failed"):
            self.pp.update["state"] = "available"
            self.start_update()
            self.open_control_room()

    def quit(self, *_):
        log.info("quitting")
        self.stop_server()
        if self.icon:
            self.icon.stop()

    # ----- tray -----
    def refresh_menu(self):
        if self.icon:
            self.icon.update_menu()

    def run_tray(self):
        import pystray
        from PIL import Image

        def checked(mode):
            return lambda item: self.pp.backend.name == mode

        menu = pystray.Menu(
            pystray.MenuItem("Open control room", self.open_control_room, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Xbox controller mode", self.set_mode("xbox"), checked=checked("xbox"), radio=True),
            pystray.MenuItem("Keyboard mode", self.set_mode("keyboard"), checked=checked("keyboard"), radio=True),
            pystray.MenuItem("Lock room", self.toggle_lock, checked=lambda item: self.pp.room.locked),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(lambda item: f"Update to {self.pp.update['version']}" if self.pp.update else "Update",
                             self.update_from_tray, visible=lambda item: bool(self.pp.update)),
            pystray.MenuItem("Quit PhonePad", self.quit),
        )
        image = Image.open(os.path.join(RESOURCES, "assets", "tray.png"))
        self.icon = pystray.Icon("PhonePad", image, "PhonePad - phones as controllers", menu)

        def on_ready(icon):
            icon.visible = True
            try:
                icon.notify("PhonePad is running. Scan the QR code in the control room to join.", "PhonePad")
            except Exception:
                pass

        self.icon.run(setup=on_ready)   # blocks until Quit


def setup_logging():
    os.makedirs(DATA_DIR, exist_ok=True)
    handler = RotatingFileHandler(os.path.join(DATA_DIR, "phonepad.log"), maxBytes=256_000, backupCount=1,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


def main():
    setup_logging()
    if already_running():
        message_box("PhonePad is already running. Find it in the system tray, next to the clock.")
        return
    try:
        app = DesktopApp()
        app.start_server()
    except Exception as e:
        log.exception("startup failed")
        message_box(f"PhonePad couldn't start: {e}\n\nDetails are in {DATA_DIR}\\phonepad.log")
        return
    app.open_control_room()
    app.updater.start()
    try:
        app.run_tray()
    except Exception:
        log.exception("tray unavailable")   # e.g. no system tray: keep running until the window's Quit
        message_box("PhonePad is running, but the tray icon couldn't start. Close this box to stop PhonePad.")
        app.stop_server()


if __name__ == "__main__":
    main()
