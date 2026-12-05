"""Attack the server directly and check each defence holds."""
import asyncio, json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import server
from aiohttp import web, ClientSession, WSMsgType, WSServerHandshakeError

PORT = 8767
BASE = f"http://127.0.0.1:{PORT}"
ORIGIN = {"Origin": BASE}
ok = True
def check(name, cond):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + name)

async def ws_status(s, headers):
    try:
        ws = await s.ws_connect(BASE + "/ws", headers=headers); await ws.close(); return 101
    except WSServerHandshakeError as e:
        return e.status

async def join(s, auth, headers=ORIGIN):
    ws = await s.ws_connect(BASE + "/ws", headers=headers)
    await ws.send_str(json.dumps({"t": "auth", **auth}))
    msg = await ws.receive()
    return ws, (json.loads(msg.data) if msg.type == WSMsgType.TEXT else msg)

async def main():
    # unit checks
    check("public IP refused", not server.is_local_network("8.8.8.8"))
    check("home Wi-Fi IP allowed", server.is_local_network("192.168.1.20"))
    check("hotspot IP allowed", server.is_local_network("192.168.137.5"))
    check("hostname in Host refused (DNS rebinding)", not server.host_is_ip_literal("evil.example:8765"))
    check("IP in Host allowed", server.host_is_ip_literal("192.168.1.5:8765") and server.host_is_ip_literal("[::1]:8765"))

    # updater rules
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "desktop"))
    import updater
    check("newer release detected", updater.is_newer("v3.2.0", "3.1.0") and updater.is_newer("v3.10.0", "3.9.9"))
    check("same, older or odd versions ignored", not updater.is_newer("v3.1.0", "3.1.0")
          and not updater.is_newer("v3.0.9", "3.1.0") and not updater.is_newer("v4.0.0-beta", "3.1.0"))
    R = server.REPO
    check("downloads only from PhonePad's own GitHub releases",
          updater._allowed(f"https://github.com/{R}/releases/download/v3.2.0/PhonePad-Setup-3.2.0.exe", R)
          and not updater._allowed("https://github.com/someone/else/releases/download/v1/x.exe", R)
          and not updater._allowed(f"http://github.com/{R}/releases/download/v3.2.0/x.exe", R)
          and not updater._allowed("https://evil.example/PhonePad-Setup.exe", R))

    pp = server.PhonePad("mock", PORT, ["127.0.0.1"])
    runner = web.AppRunner(server.build_app(pp)); await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", PORT).start()
    async with ClientSession() as s:
        r = await s.get(BASE + "/")
        csp = r.headers.get("Content-Security-Policy", ""); body = await r.text()
        nonce = csp.split("'nonce-")[1].split("'")[0]
        check("page has strict CSP with matching nonce", "default-src 'none'" in csp and f'nonce="{nonce}"' in body)
        check("security headers set", r.headers.get("X-Frame-Options") == "DENY" and r.headers.get("X-Content-Type-Options") == "nosniff")
        check("no internet resources in phone page", "googleapis" not in body and "https://" not in body)
        r = await s.get(BASE + "/", headers={"Host": "evil.example:8767"})
        check("hostname Host header refused (421)", r.status == 421)
        r = await s.get(BASE + "/static/../server.py")
        check("path traversal blocked", r.status in (403, 404))
        r = await s.get(BASE + "/static/")
        check("no directory listing", r.status in (403, 404))

        check("WebSocket without Origin refused", await ws_status(s, {}) == 403)
        check("WebSocket from another website refused", await ws_status(s, {"Origin": "http://evil.example"}) == 403)

        ws, m = await join(s, {"k": "wrong"})
        check("wrong room key denied", m.get("reason") == "key")
        ws, m = await join(s, {"k": pp.room.key})
        check("room key from QR joins", m.get("t") == "hello"); await ws.close()

        # auth timeout
        ws = await s.ws_connect(BASE + "/ws", headers=ORIGIN); t0 = time.time()
        msg = await ws.receive(timeout=6)
        check("silent connection dropped after ~3 s", msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSED) and 2.5 < time.time() - t0 < 4.5)

        # code brute force
        wrong = "000000" if pp.room.code != "000000" else "111111"
        reasons = []
        for _ in range(6):
            ws, m = await join(s, {"code": wrong}); reasons.append(m.get("reason"))
        check("5 wrong codes then lockout", reasons[:4] == ["code"] * 4 and reasons[4] == "wait" and reasons[5] == "wait")
        ws, m = await join(s, {"code": pp.room.code})
        check("even the right code waits during lockout", m.get("reason") == "wait")
        pp.failures.clear()
        ws, m = await join(s, {"code": pp.room.code})
        check("right code joins and receives key", m.get("t") == "hello" and m.get("k") == pp.room.key)

        # oversized message
        await ws.send_bytes(b"x" * 4096); msg = await ws.receive(timeout=2)
        check("oversized message closes connection", msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR))

        # button mashing / flood: never disconnects, newest state always wins
        applied = []
        orig_create = pp.backend.create
        class RecPad:
            def apply(self, st): applied.append(st)
            def reset(self): pass
            def close(self): pass
        pp.backend.create = lambda cb: RecPad()
        ws, m = await join(s, {"k": pp.room.key})
        t0 = time.perf_counter()
        for i in range(3000):
            await ws.send_bytes(server.PACKET.pack(i % 2, 0, 0, 0, 0, 0, 0))   # press, release, press...
        await ws.send_bytes(server.PACKET.pack(0b100, 0, 0, 0, 0, 0, 0))       # finally hold X
        await asyncio.sleep(0.3)
        took = time.perf_counter() - t0
        check("3000-message burst keeps the phone connected", not ws.closed)
        check("after a burst the newest state is the one applied", applied and applied[-1]["b"] == 0b100)
        check("burst is merged to at most ~500 updates a second",
              len(applied) <= int(took / server.MIN_APPLY_GAP) + 5)
        # normal mashing (fast but human): every press and release gets through
        applied.clear()
        for i in range(40):
            await ws.send_bytes(server.PACKET.pack(1 if i % 2 == 0 else 0, 0, 0, 0, 0, 0, 0))
            await asyncio.sleep(0.025)                                         # 20 taps a second
        await asyncio.sleep(0.05)
        check("human-speed mashing: no press or release lost", len(applied) == 40)
        await ws.close()
        pp.backend.create = orig_create

        # player numbers come from the real Windows slot
        for idx, want in ((0, 1), (1, 2), (None, 1)):
            class SlotPad(RecPad):
                def user_index(self, wait=1.5, _i=idx): return _i
            pp.backend.create = lambda cb, P=SlotPad: P()
            ws, m = await join(s, {"k": pp.room.key})
            check(f"Windows slot {idx} shows as Player {want}", m.get("player") == want)
            await ws.close()
            await asyncio.sleep(0.05)
        pp.backend.create = orig_create

        # host API
        H = {"X-PhonePad-Key": pp.host_key}
        r = await s.get(BASE + "/api/state"); check("host API needs host key", r.status == 403)
        r = await s.get(BASE + "/api/state", headers={"X-PhonePad-Key": "guess"}); check("wrong host key refused", r.status == 403)
        r = await s.get(BASE + "/api/state", headers=H); st = await r.json()
        check("host API works with key", r.status == 200 and st["code"] == pp.room.code)
        r = await s.post(BASE + "/api/lock", headers=H, json={"locked": True}); check("POST without Origin refused", r.status == 403)
        r = await s.post(BASE + "/api/lock", headers={**H, **ORIGIN, "Content-Type": "text/plain"}, data='{"locked":true}')
        check("POST with simple content type refused (no CSRF)", r.status == 403)
        r = await s.get(BASE + "/api/state", headers={**H, "Sec-Fetch-Site": "cross-site"}); check("cross-site fetch refused", r.status == 403)
        r = await s.get(BASE + "/host"); check("control room page opens on this PC", r.status == 200)

        async def act(name, body):
            return await s.post(BASE + "/api/" + name, headers={**H, **ORIGIN}, json=body)

        # lock
        p1, m = await join(s, {"k": pp.room.key})
        await act("lock", {"locked": True})
        ws, m = await join(s, {"k": pp.room.key}); check("locked room refuses new phones", m.get("reason") == "locked")
        check("locked room keeps current players", not p1.closed and len(pp.players) == 1)
        await act("lock", {"locked": False})
        # kick
        pid = next(iter(pp.players))
        await act("kick", {"id": pid}); msg = await p1.receive(timeout=2)
        check("removed phone is disconnected", p1.close_code == 4004)
        check("removed phone can't rejoin", await ws_status(s, ORIGIN) == 403)
        old_key = pp.room.key
        await act("newcode", {})
        ws, m = await join(s, {"k": old_key}); check("new code: old key stops working", m.get("reason") == "key")
        ws, m = await join(s, {"k": pp.room.key}); check("new code: ban lifted, new key works", m.get("t") == "hello")
        # mode switch
        await act("mode", {"mode": "keyboard"}); msg = await ws.receive(timeout=2)
        check("mode switch reconnects phones", ws.close_code == 4005 and pp.backend.name == "keyboard")
        await act("mode", {"mode": "mock"})
        # pending connection limit
        pend = [await s.ws_connect(BASE + "/ws", headers=ORIGIN) for _ in range(server.MAX_PENDING)]
        check("too many half-open connections refused", await ws_status(s, ORIGIN) == 503)
        for w in pend: await w.close()
    await runner.cleanup()
    print("ALL PASS" if ok else "SOME FAILED")
asyncio.run(main())
