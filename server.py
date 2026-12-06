"""
PhonePad - turn phones into game controllers for your Windows PC.

The laptop runs this server. Phones on the same Wi-Fi scan the QR code (or type
the address and a 6-digit join code) and become extra controllers.

Modes:
  xbox      - each phone becomes its own virtual Xbox 360 controller (ViGEmBus via vgamepad).
  keyboard  - one phone presses keyboard keys. Use it if a game's anti-cheat
              refuses virtual controllers.
  mock      - no controller, for testing.

Usage:
  python server.py [--mode xbox|keyboard|mock] [--port 8765] [--no-browser]

Security model (see README, "How PhonePad keeps you safe"):
  * Only devices on private networks can reach it (home Wi-Fi, laptop hotspot).
  * A phone must prove it saw the QR code (secret room key) or knows the 6-digit
    join code. Wrong codes lock that device out for a minute.
  * Requests must name this computer by IP address (blocks DNS rebinding) and come
    from PhonePad's own page (blocks other websites, i.e. cross-site WebSocket hijacking).
  * Host controls (remove, lock, new code, mode) only answer the laptop itself and
    need a per-launch host key.
  * Messages are size-limited. Button mashing is never punished: if a phone sends
    faster than any game can read, only the newest state is kept and the phone
    stays connected. If a phone goes quiet, its buttons are released.

Player numbers: every phone shows the slot Windows really gave its controller.
With no real controller plugged in, the first phone is Player 1. With one plugged
in, phones become Player 2, 3 and 4.
"""

import argparse
import asyncio
import ctypes
import gc
import io
import ipaddress
import json
import os
import secrets
import socket
import struct
import sys
import time
import webbrowser

from aiohttp import WSMsgType, web

VERSION = "3.1.1"
REPO = "namansurve/phonepad-v3"
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(HERE, "static")
# vgamepad is vendored (see vendor/README.md); the packaged app bundles it directly.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
DRIVER_PAGE = "https://github.com/nefarius/ViGEmBus/releases/tag/v1.22.0"

# Button bit order. Must match BTN in static/index.html.
BUTTONS = ["A", "B", "X", "Y", "LB", "RB", "BACK", "START",
           "LS", "RS", "UP", "DOWN", "LEFT", "RIGHT", "GUIDE"]

# The phone sends one 12-byte packet per change:
#   uint16 buttons, int16 lx, ly, rx, ry (y already points up), uint8 lt, rt
PACKET = struct.Struct("<HhhhhBB")
NEUTRAL = {"b": 0, "lx": 0.0, "ly": 0.0, "rx": 0.0, "ry": 0.0, "lt": 0.0, "rt": 0.0}

# The phone resends every 100 ms. If nothing arrives for this long (phone locked,
# Wi-Fi dropped), let go of everything so no one is stuck sprinting.
HEARTBEAT_TIMEOUT = 0.6

# Security limits
AUTH_TIMEOUT = 3.0         # seconds a new connection gets to prove itself
MAX_PENDING = 8            # connections allowed to be mid-join at once
MAX_MESSAGE = 1024         # bytes; real messages are 12 to ~40 bytes
# Mashing protection. A phone sends ~10 packets per second at rest and up to
# ~150 while mashing and moving both sticks. Games read controllers 60 to 240
# times a second, so applying more than 500 states a second gains nothing.
# Faster packets are merged: the newest state always wins and is applied a
# moment later, so a press or release is never lost and nobody is disconnected.
MIN_APPLY_GAP = 0.002      # seconds between controller updates (500 per second)
TEXT_PER_SECOND = 20       # pings are once a second; extra text messages are ignored
CODE_TRIES = 5            # wrong join codes per device before a lockout
CODE_LOCKOUT = 60          # seconds


def decode(data):
    b, lx, ly, rx, ry, lt, rt = PACKET.unpack(data)
    return {"b": b, "lx": lx / 32767, "ly": ly / 32767, "rx": rx / 32767,
            "ry": ry / 32767, "lt": lt / 255, "rt": rt / 255}


class BackendUnavailable(Exception):
    pass


# ---------------------------------------------------------------------------
# Xbox mode: one virtual Xbox 360 controller per phone (ViGEmBus via vgamepad)
# ---------------------------------------------------------------------------
class XboxPad:
    def __init__(self, vg, on_notify):
        self.pad = vg.VX360Gamepad()
        X = vg.XUSB_BUTTON
        self.map = {
            "A": X.XUSB_GAMEPAD_A, "B": X.XUSB_GAMEPAD_B,
            "X": X.XUSB_GAMEPAD_X, "Y": X.XUSB_GAMEPAD_Y,
            "LB": X.XUSB_GAMEPAD_LEFT_SHOULDER, "RB": X.XUSB_GAMEPAD_RIGHT_SHOULDER,
            "BACK": X.XUSB_GAMEPAD_BACK, "START": X.XUSB_GAMEPAD_START,
            "LS": X.XUSB_GAMEPAD_LEFT_THUMB, "RS": X.XUSB_GAMEPAD_RIGHT_THUMB,
            "UP": X.XUSB_GAMEPAD_DPAD_UP, "DOWN": X.XUSB_GAMEPAD_DPAD_DOWN,
            "LEFT": X.XUSB_GAMEPAD_DPAD_LEFT, "RIGHT": X.XUSB_GAMEPAD_DPAD_RIGHT,
            "GUIDE": X.XUSB_GAMEPAD_GUIDE,
        }
        try:
            def _cb(client, target, large_motor, small_motor, led_number, user_data):
                on_notify(large_motor, small_motor, led_number)
            self._cb = _cb  # keep a reference so it is not garbage collected
            self.pad.register_notification(callback_function=_cb)
        except Exception:
            pass

    def user_index(self, wait=1.5):
        """Ask Windows which XInput slot (0-3) this controller got, i.e. what games
        call Player 1-4. Windows assigns it a moment after the controller plugs in,
        so retry briefly. Returns None if it never answers. Blocking: run in a thread."""
        try:
            from vgamepad.win import vigem_client as vcli
        except Exception:
            return None
        index = ctypes.c_ulong(0)
        deadline = time.monotonic() + wait
        while True:
            try:
                err = vcli.vigem_target_x360_get_user_index(
                    self.pad._busp, self.pad._devicep, ctypes.byref(index))
            except Exception:
                return None
            if err == 0x20000000 and index.value <= 3:   # VIGEM_ERROR_NONE
                return int(index.value)
            if time.monotonic() > deadline:
                return None
            time.sleep(0.05)

    def apply(self, s):
        for i, name in enumerate(BUTTONS):
            if s["b"] >> i & 1:
                self.pad.press_button(button=self.map[name])
            else:
                self.pad.release_button(button=self.map[name])
        self.pad.left_joystick_float(x_value_float=s["lx"], y_value_float=s["ly"])
        self.pad.right_joystick_float(x_value_float=s["rx"], y_value_float=s["ry"])
        self.pad.left_trigger_float(value_float=s["lt"])
        self.pad.right_trigger_float(value_float=s["rt"])
        self.pad.update()

    def reset(self):
        self.pad.reset()
        self.pad.update()

    def close(self):
        try:
            self.reset()
            self.pad.unregister_notification()
        except Exception:
            pass
        del self.pad
        gc.collect()


class XboxBackend:
    name = "xbox"
    max_players = 4

    def __init__(self):
        try:
            import vgamepad as vg
        except Exception as e:
            raise BackendUnavailable(
                f"Could not load the virtual controller library ({e}). "
                "Install the ViGEmBus driver, or use keyboard mode.")
        self.vg = vg

    def probe(self):
        """Create and remove one controller to check the driver works."""
        try:
            pad = self.vg.VX360Gamepad()
            del pad
            gc.collect()
            return True
        except Exception:
            return False

    def create(self, on_notify):
        return XboxPad(self.vg, on_notify)


# ---------------------------------------------------------------------------
# Keyboard mode: the phone presses keys (Windows SendInput with scan codes)
# ---------------------------------------------------------------------------
# Edit this table to match the keys you bind in the game's keyboard settings.
KEYMAP = {
    "MOVE_UP": "W", "MOVE_DOWN": "S", "MOVE_LEFT": "A", "MOVE_RIGHT": "D",
    "A": "K", "B": "L", "X": "J", "Y": "I",
    "LB": "U", "RB": "O", "LT": "C", "RT": "SPACE",
    "START": "ESC", "BACK": "TAB", "GUIDE": "ENTER",
    "LS": "Q", "RS": "E",
    "UP": "UP", "DOWN": "DOWN", "LEFT": "LEFT", "RIGHT": "RIGHT",
    "SKILL_UP": "NUM8", "SKILL_DOWN": "NUM2", "SKILL_LEFT": "NUM4", "SKILL_RIGHT": "NUM6",
}

# (scan code, extended?)
SCANCODES = {
    "ESC": (0x01, False), "TAB": (0x0F, False), "SPACE": (0x39, False), "ENTER": (0x1C, False),
    "Q": (0x10, False), "W": (0x11, False), "E": (0x12, False), "R": (0x13, False),
    "T": (0x14, False), "Y": (0x15, False), "U": (0x16, False), "I": (0x17, False),
    "O": (0x18, False), "P": (0x19, False), "A": (0x1E, False), "S": (0x1F, False),
    "D": (0x20, False), "F": (0x21, False), "G": (0x22, False), "H": (0x23, False),
    "J": (0x24, False), "K": (0x25, False), "L": (0x26, False), "Z": (0x2C, False),
    "X": (0x2D, False), "C": (0x2E, False), "V": (0x2F, False), "B": (0x30, False),
    "N": (0x31, False), "M": (0x32, False), "LSHIFT": (0x2A, False), "LCTRL": (0x1D, False),
    "UP": (0x48, True), "DOWN": (0x50, True), "LEFT": (0x4B, True), "RIGHT": (0x4D, True),
    "NUM8": (0x48, False), "NUM2": (0x50, False), "NUM4": (0x4B, False), "NUM6": (0x4D, False),
    "1": (0x02, False), "2": (0x03, False), "3": (0x04, False), "4": (0x05, False),
}


class KeyboardPad:
    STICK = 0.45     # how far the stick must move before a direction key is held
    TRIGGER = 0.5

    def __init__(self):
        self.held = set()
        self._setup_sendinput()

    def _setup_sendinput(self):
        if os.name != "nt":
            self._send = lambda key, up: None
            return
        from ctypes import wintypes
        ULONG_PTR = ctypes.c_size_t

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ULONG_PTR)]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                        ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("u", _U)]

        user32 = ctypes.WinDLL("user32", use_last_error=True)

        def send(key, up):
            code, ext = SCANCODES[key]
            flags = 0x0008  # KEYEVENTF_SCANCODE
            if ext:
                flags |= 0x0001
            if up:
                flags |= 0x0002
            inp = INPUT(type=1, u=_U(ki=KEYBDINPUT(0, code, flags, 0, 0)))
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

        self._send = send

    def _wanted(self, s):
        keys = set()
        t = self.STICK
        if s["ly"] > t: keys.add(KEYMAP["MOVE_UP"])
        if s["ly"] < -t: keys.add(KEYMAP["MOVE_DOWN"])
        if s["lx"] < -t: keys.add(KEYMAP["MOVE_LEFT"])
        if s["lx"] > t: keys.add(KEYMAP["MOVE_RIGHT"])
        if s["ry"] > t: keys.add(KEYMAP["SKILL_UP"])
        if s["ry"] < -t: keys.add(KEYMAP["SKILL_DOWN"])
        if s["rx"] < -t: keys.add(KEYMAP["SKILL_LEFT"])
        if s["rx"] > t: keys.add(KEYMAP["SKILL_RIGHT"])
        if s["lt"] > self.TRIGGER: keys.add(KEYMAP["LT"])
        if s["rt"] > self.TRIGGER: keys.add(KEYMAP["RT"])
        for i, name in enumerate(BUTTONS):
            if s["b"] >> i & 1 and name in KEYMAP:
                keys.add(KEYMAP[name])
        return {k for k in keys if k in SCANCODES}

    def apply(self, s):
        want = self._wanted(s)
        for k in self.held - want:
            self._send(k, True)
        for k in want - self.held:
            self._send(k, False)
        self.held = want

    def reset(self):
        for k in self.held:
            self._send(k, True)
        self.held = set()

    def close(self):
        self.reset()


class KeyboardBackend:
    name = "keyboard"
    max_players = 1  # there is only one keyboard

    def probe(self):
        return True

    def create(self, on_notify):
        return KeyboardPad()


class MockBackend:
    """For testing without Windows."""
    name = "mock"
    max_players = 4

    class Pad:
        def apply(self, s): pass
        def reset(self): pass
        def close(self): pass

    def probe(self):
        return True

    def create(self, on_notify):
        return self.Pad()


BACKENDS = {"xbox": XboxBackend, "keyboard": KeyboardBackend, "mock": MockBackend}


# ---------------------------------------------------------------------------
# Network checks
# ---------------------------------------------------------------------------
def is_local_network(addr):
    """True for loopback and private-network addresses (home Wi-Fi, hotspot)."""
    try:
        ip = ipaddress.ip_address(addr)
    except (TypeError, ValueError):
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_private or ip.is_link_local


def is_loopback(addr):
    try:
        ip = ipaddress.ip_address(addr)
    except (TypeError, ValueError):
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def host_is_ip_literal(host):
    """Accept 'localhost' or an IP address (with optional port) in the Host header.
    Hostnames are refused, which is what defeats DNS rebinding."""
    if not host:
        return False
    if host.startswith("["):  # [IPv6]:port
        name = host[1:host.find("]")] if "]" in host else ""
    else:
        name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    if name == "localhost":
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def device_label(user_agent):
    ua = user_agent or ""
    if "iPhone" in ua:
        return "iPhone"
    if "iPad" in ua:
        return "iPad"
    if "Android" in ua:
        return "Android phone"
    return "Phone"


# ---------------------------------------------------------------------------
# Room and players
# ---------------------------------------------------------------------------
class Room:
    def __init__(self):
        self.locked = False
        self.banned = set()
        self.new_codes()

    def new_codes(self):
        self.key = secrets.token_urlsafe(16)                 # 128-bit secret inside the QR code
        self.code = f"{secrets.randbelow(10 ** 6):06d}"     # for typing by hand


class Player:
    def __init__(self, slot, ip, device, ws, pad):
        self.id = secrets.token_hex(4)
        self.slot = slot
        self.ip = ip
        self.device = device
        self.ws = ws
        self.pad = pad
        self.number = slot + 1  # replaced by the real Windows slot as soon as it is known
        self.rtt = None


class PhonePad:
    def __init__(self, mode, port, addresses=None, on_install_driver=None, on_update=None):
        self.port = port
        self.on_update = on_update   # desktop app: download, verify and run a newer installer
        self.update = None           # {"version", "url", "state", "error"} when a newer release exists
        self.addresses = addresses or [lan_ip()]
        self.host_key = secrets.token_urlsafe(24)
        self.room = Room()
        self.players = {}       # id -> Player
        self.pending = 0
        self.failures = {}      # ip -> (count, locked_until)
        self.on_install_driver = on_install_driver
        self.backend = None
        self.driver_ok = None
        self.set_backend(mode)

    # ----- state -----
    def set_backend(self, mode):
        backend = BACKENDS[mode]()          # may raise BackendUnavailable
        self.backend = backend
        self.driver_ok = backend.probe()

    def phone_url(self, address=None):
        return f"http://{address or self.addresses[0]}:{self.port}/#k={self.room.key}"

    def host_url(self):
        return f"http://127.0.0.1:{self.port}/host#hk={self.host_key}"

    def free_slot(self):
        used = {p.slot for p in self.players.values()}
        for i in range(self.backend.max_players):
            if i not in used:
                return i
        return None

    def state(self):
        return {
            "version": VERSION,
            "mode": self.backend.name,
            "driver": self.driver_ok,
            "canInstallDriver": self.on_install_driver is not None,
            "update": self.update if self.on_update else None,
            "locked": self.room.locked,
            "code": self.room.code,
            "port": self.port,
            "addresses": [{"ip": a, "url": self.phone_url(a), "qr": qr_svg(self.phone_url(a))}
                          for a in self.addresses],
            "max": self.backend.max_players,
            "players": sorted(({"id": p.id, "number": p.number, "device": p.device,
                                "ip": p.ip, "rtt": p.rtt} for p in self.players.values()),
                              key=lambda p: p["number"]),
        }

    # ----- host actions -----
    async def kick(self, player_id):
        p = self.players.get(player_id)
        if not p:
            return False
        self.room.banned.add(p.ip)  # until "New code" or restart
        await p.ws.close(code=4004, message=b"removed")
        return True

    def lock(self, locked):
        self.room.locked = bool(locked)

    def new_codes(self):
        self.room.new_codes()
        self.room.banned.clear()
        self.failures.clear()

    async def set_mode(self, mode):
        if mode not in BACKENDS or mode == self.backend.name:
            return
        self.set_backend(mode)
        for p in list(self.players.values()):
            await p.ws.close(code=4005, message=b"mode changed")  # phones reconnect by themselves

    def recheck_driver(self):
        self.driver_ok = self.backend.probe()

    # ----- join checks -----
    def check_code(self, ip, code):
        count, until = self.failures.get(ip, (0, 0))
        now = time.monotonic()
        if until > now:
            return "wait", int(until - now) + 1
        if isinstance(code, str) and secrets.compare_digest(code.encode(), self.room.code.encode()):
            self.failures.pop(ip, None)
            return "ok", 0
        count += 1
        if count >= CODE_TRIES:
            self.failures[ip] = (0, now + CODE_LOCKOUT)
            return "wait", CODE_LOCKOUT
        self.failures[ip] = (count, 0)
        return "bad", CODE_TRIES - count

    def check_key(self, key):
        return isinstance(key, str) and secrets.compare_digest(key.encode(), self.room.key.encode())


_qr_cache = {}


def qr_svg(text):
    if text not in _qr_cache:
        try:
            import qrcode
            import qrcode.image.svg
            img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, border=1)
            buf = io.BytesIO()
            img.save(buf)
            _qr_cache.clear()
            _qr_cache[text] = buf.getvalue().decode()
        except Exception:
            return ""
    return _qr_cache[text]


# ---------------------------------------------------------------------------
# Web server
# ---------------------------------------------------------------------------
def page(name, request):
    """Serve an HTML page with a fresh CSP nonce for its inline script and style."""
    nonce = secrets.token_urlsafe(16)
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        html = f.read().replace("__NONCE__", nonce)
    resp = web.Response(text=html, content_type="text/html")
    resp.headers["Content-Security-Policy"] = (
        f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'self' 'nonce-{nonce}'; "
        f"img-src 'self' data:; font-src 'self'; manifest-src 'self'; "
        f"connect-src 'self' ws://{request.host}; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
    return resp


@web.middleware
async def guard(request, handler):
    # 1. Only devices on the local network (or this computer) may talk to us.
    if not is_local_network(request.remote):
        raise web.HTTPForbidden(text="PhonePad only accepts devices on your local network.")
    # 2. The address used must be an IP or localhost, never a hostname (DNS rebinding).
    if not host_is_ip_literal(request.host):
        raise web.HTTPMisdirectedRequest(text="Open PhonePad by its IP address.")
    resp = await handler(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    resp.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def same_origin(request):
    return request.headers.get("Origin") == f"http://{request.host}"


def build_app(pp):
    app = web.Application(middlewares=[guard], client_max_size=4096)

    async def index(request):
        return page("index.html", request)

    async def host(request):
        if not is_loopback(request.remote):
            raise web.HTTPForbidden(text="The control room only opens on the PC running PhonePad.")
        return page("host.html", request)

    async def healthz(request):
        if not is_loopback(request.remote):
            raise web.HTTPForbidden()
        return web.Response(text="phonepad")

    def require_host(request):
        ok = (is_loopback(request.remote)
              and secrets.compare_digest(request.headers.get("X-PhonePad-Key", "").encode(),
                                         pp.host_key.encode()))
        if request.method == "POST":
            ok = ok and same_origin(request) and request.content_type == "application/json"
        if request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            ok = False
        if not ok:
            raise web.HTTPForbidden()

    async def api_state(request):
        require_host(request)
        return web.json_response(pp.state())

    async def api_action(request):
        require_host(request)
        try:
            body = await request.json()
        except ValueError:
            raise web.HTTPBadRequest()
        action = request.match_info["action"]
        if action == "kick":
            await pp.kick(str(body.get("id", "")))
        elif action == "lock":
            pp.lock(body.get("locked"))
        elif action == "newcode":
            pp.new_codes()
        elif action == "mode":
            try:
                await pp.set_mode(str(body.get("mode", "")))
            except BackendUnavailable as e:
                return web.json_response({"error": str(e)}, status=409)
        elif action == "driver":
            if pp.on_install_driver:
                pp.on_install_driver()
        elif action == "recheck":
            pp.recheck_driver()
        elif action == "update":
            if pp.on_update and pp.update and pp.update.get("state") in ("available", "failed"):
                pp.on_update()           # runs in its own thread; progress shows in state()
        elif action == "update-later":
            if pp.update and pp.update.get("state") in ("available", "failed"):
                pp.update["state"] = "later"
        else:
            raise web.HTTPNotFound()
        return web.json_response(pp.state())

    async def ws_handler(request):
        ip = request.remote
        if not same_origin(request):   # cross-site WebSocket hijacking
            raise web.HTTPForbidden(text="Bad origin.")
        if ip in pp.room.banned:
            raise web.HTTPForbidden(text="Removed by the host.")
        if pp.pending >= MAX_PENDING:
            raise web.HTTPServiceUnavailable()

        ws = web.WebSocketResponse(heartbeat=5, compress=False, max_msg_size=MAX_MESSAGE)
        await ws.prepare(request)
        sock = request.transport.get_extra_info("socket") if request.transport else None
        if sock is not None:
            # Send replies at once instead of waiting to batch small packets (Nagle).
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

        async def deny(reason, msg, **extra):
            await ws.send_json({"t": "denied", "reason": reason, "msg": msg, **extra})
            await ws.close(code=4003)
            return ws

        # ----- 1. prove you belong: room key (from the QR code) or the 6-digit code -----
        pp.pending += 1
        try:
            first = await asyncio.wait_for(ws.receive(), AUTH_TIMEOUT)
        except asyncio.TimeoutError:
            await ws.close(code=4003)
            return ws
        finally:
            pp.pending -= 1
        try:
            hello = json.loads(first.data) if first.type == WSMsgType.TEXT else {}
        except ValueError:
            hello = {}
        if not isinstance(hello, dict) or hello.get("t") != "auth":
            await ws.close(code=4003)
            return ws
        if "code" in hello:
            result, n = pp.check_code(ip, hello.get("code"))
            if result == "wait":
                return await deny("wait", f"Too many wrong codes. Try again in {n} seconds.", seconds=n)
            if result == "bad":
                return await deny("code", "That code doesn't match the one on the laptop.")
        elif not pp.check_key(hello.get("k")):
            return await deny("key", "This link has expired. Scan the new QR code or type the join code.")
        if pp.room.locked:
            return await deny("locked", "The room is locked. Ask the host to unlock it in PhonePad.")
        slot = pp.free_slot()
        if slot is None:
            msg = ("Keyboard mode supports one phone. Switch to Xbox mode for more players."
                   if pp.backend.name == "keyboard" else "All controller slots are taken.")
            return await deny("full", msg)

        # ----- 2. create the controller -----
        loop = asyncio.get_running_loop()
        outbox = asyncio.Queue(maxsize=64)
        player = None

        def push(msg):
            if not outbox.full():
                outbox.put_nowait(msg)

        def on_notify(large, small, led):
            # Windows reports the controller's real slot (0-3): what the game calls Player 1-4.
            # Runs on the driver's thread, so only hand values over to the event loop.
            if 0 <= led <= 3 and player and player.number != led + 1:
                player.number = led + 1
                loop.call_soon_threadsafe(push, {"t": "player", "player": led + 1})
            if large or small:
                loop.call_soon_threadsafe(push, {"t": "rumble", "large": large, "small": small})

        try:
            pad = pp.backend.create(on_notify)
        except Exception:
            return await deny("driver", "The PC couldn't create a controller. Check PhonePad on the laptop.")
        player = Player(slot, ip, device_label(request.headers.get("User-Agent")), ws, pad)
        pp.players[player.id] = player
        # Ask Windows for the controller's real slot before greeting the phone, so a
        # phone is "Player 1" when no real controller is plugged in.
        if hasattr(pad, "user_index"):
            idx = await loop.run_in_executor(None, pad.user_index)
            if idx is not None:
                player.number = idx + 1
        await ws.send_json({"t": "hello", "player": player.number, "mode": pp.backend.name,
                            "k": pp.room.key})

        # ----- 3. play -----
        last_seen = time.monotonic()
        current = NEUTRAL       # what the virtual controller is showing now
        latest = NEUTRAL        # newest state from the phone (may be waiting to be applied)
        last_apply = 0.0
        flush_handle = None
        text_window, text_count = time.monotonic(), 0

        def apply_latest():
            nonlocal current, last_apply, flush_handle
            flush_handle = None
            if latest != current:
                pad.apply(latest)
                current = latest
            last_apply = time.monotonic()

        async def sender():
            while True:
                m = await outbox.get()
                if ws.closed:
                    return
                await ws.send_json(m)

        async def watchdog():
            nonlocal current, latest, flush_handle
            while not ws.closed:
                await asyncio.sleep(0.1)
                if current != NEUTRAL and time.monotonic() - last_seen > HEARTBEAT_TIMEOUT:
                    if flush_handle:
                        flush_handle.cancel()
                        flush_handle = None
                    pad.reset()
                    current = latest = NEUTRAL

        tasks = [asyncio.create_task(sender()), asyncio.create_task(watchdog())]
        try:
            async for msg in ws:
                now = time.monotonic()
                last_seen = now
                if msg.type == WSMsgType.BINARY:
                    if len(msg.data) != PACKET.size:
                        continue
                    latest = decode(msg.data)
                    if latest == current or flush_handle:
                        continue        # a keepalive, or an update is already scheduled
                    wait = MIN_APPLY_GAP - (now - last_apply)
                    if wait <= 0:
                        apply_latest()  # the normal case: applied the instant it arrives
                    else:
                        # Faster than any game reads: merge, newest state wins.
                        flush_handle = loop.call_later(wait, apply_latest)
                elif msg.type == WSMsgType.TEXT:
                    if now - text_window >= 1.0:
                        text_window, text_count = now, 0
                    text_count += 1
                    if text_count > TEXT_PER_SECOND:
                        continue
                    try:
                        data = json.loads(msg.data)
                    except ValueError:
                        continue
                    if isinstance(data, dict) and data.get("t") == "ping":
                        rtt = data.get("rtt")
                        if isinstance(rtt, (int, float)) and 0 <= rtt < 10000:
                            player.rtt = int(rtt)
                        await ws.send_str('{"t":"pong"}')
        finally:
            if flush_handle:
                flush_handle.cancel()
            for t in tasks:
                t.cancel()
            pad.close()
            pp.players.pop(player.id, None)
        return ws

    app.router.add_get("/", index)
    app.router.add_get("/host", host)
    app.router.add_get("/healthz", healthz)
    app.router.add_get("/api/state", api_state)
    app.router.add_post("/api/{action}", api_action)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/static", STATIC, show_index=False, follow_symlinks=False)
    return app


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent, this just picks the main adapter
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def lan_ips():
    """Every private IPv4 address of this PC, main one first (Wi-Fi, laptop hotspot...)."""
    found = [lan_ip()]
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in found and is_local_network(ip) and not is_loopback(ip):
                found.append(ip)
    except OSError:
        pass
    if len(found) > 1 and found[0] == "127.0.0.1":
        found.pop(0)
    return found


def free_port(start=8765, tries=10):
    for port in range(start, start + tries):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("0.0.0.0", port))
            return port
        except OSError:
            continue
        finally:
            s.close()
    raise OSError("No free port between %d and %d" % (start, start + tries - 1))


def main():
    ap = argparse.ArgumentParser(description="PhonePad controller server")
    ap.add_argument("--mode", choices=list(BACKENDS), default="xbox")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="don't open the control room")
    args = ap.parse_args()

    try:
        pp = PhonePad(args.mode, free_port(args.port), lan_ips(),
                      on_install_driver=lambda: webbrowser.open(DRIVER_PAGE))
    except BackendUnavailable as e:
        sys.exit(f"\n{e}\n  Or start in keyboard mode:  python server.py --mode keyboard\n")

    print(f"\n  PhonePad {VERSION} is running  -  mode: {pp.backend.name}")
    if pp.driver_ok is False:
        print(f"  ! The controller driver isn't working. Install ViGEmBus 1.22 from {DRIVER_PAGE}")
        print("    or use keyboard mode: python server.py --mode keyboard")
    print(f"  Phones (same Wi-Fi): scan the QR code, or open http://{pp.addresses[0]}:{pp.port}")
    print(f"  Join code: {pp.room.code[:3]} {pp.room.code[3:]}")
    try:
        import qrcode
        q = qrcode.QRCode(border=1)
        q.add_data(pp.phone_url())
        q.print_ascii(invert=True)
    except Exception:
        pass
    print("  Control room (players, remove, lock, new code) opens in your browser.")
    print("  Press Ctrl+C to stop.\n")
    if not args.no_browser:
        webbrowser.open(pp.host_url())
    web.run_app(build_app(pp), host="0.0.0.0", port=pp.port, print=None)


if __name__ == "__main__":
    main()
