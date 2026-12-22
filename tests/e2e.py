"""End-to-end: real server code + recording backend + headless phone page with touch."""
import asyncio, sys, time
import os; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import server
from aiohttp import web
from playwright.async_api import async_playwright

LOG = []  # (time, state)
class RecBackend:
    name = "rec"; max_players = 4
    class Pad:
        def apply(self, s): LOG.append((time.perf_counter(), s))
        def reset(self): LOG.append((time.perf_counter(), "RESET"))
        def close(self): pass
    def probe(self): return True
    def create(self, on_rumble): return self.Pad()
server.BACKENDS["rec"] = RecBackend

def bits(*names): return sum(1 << server.BUTTONS.index(n) for n in names)

async def touch(cdp, typ, pts):
    await cdp.send("Input.dispatchTouchEvent", {"type": typ, "touchPoints": [{"x": x, "y": y, "id": i} for i, (x, y) in pts]})

def center(box): return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

async def last():
    await asyncio.sleep(0.15)
    return LOG[-1][1]

async def main():
    pp = server.PhonePad("rec", 8766, ["127.0.0.1"])
    runner = web.AppRunner(server.build_app(pp))
    await runner.setup(); await web.TCPSite(runner, "127.0.0.1", 8766).start()
    ok = True
    def check(name, cond):
        nonlocal ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + name)
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 844, "height": 390}, has_touch=True, is_mobile=True, device_scale_factor=2)
        pg = await ctx.new_page()
        errors = []; pg.on("pageerror", lambda e: errors.append(str(e)))
        # Join by typing the code (no key in the URL)
        await pg.goto("http://127.0.0.1:8766/")
        check("no key: code entry shown", await pg.locator("#codeInput").is_visible())
        await pg.fill("#codeInput", "000000" if pp.room.code != "000000" else "111111"); await pg.click("#joinBtn"); await pg.wait_for_timeout(500)
        check("wrong code rejected with message", "doesn't match" in await pg.locator("#joinError").text_content())
        await pg.fill("#codeInput", pp.room.code); await pg.click("#joinBtn"); await pg.wait_for_timeout(600)
        check("right code joins", len(pp.players) == 1)
        # Join by QR link (key after #), as a fresh page like a camera scan opens
        await pg.close(); await asyncio.sleep(0.3)
        pg = await ctx.new_page(); pg.on("pageerror", lambda e: errors.append(str(e)))
        await pg.goto(pp.phone_url("127.0.0.1")); await pg.wait_for_timeout(300)
        check("key stripped from address bar", "#" not in pg.url)
        await pg.click("#joinBtn"); await pg.wait_for_timeout(600)
        cdp = await ctx.new_cdp_session(pg)

        A = center(await pg.locator('.fb[data-b="A"]').bounding_box())
        B = center(await pg.locator('.fb[data-b="B"]').bounding_box())
        await touch(cdp, "touchStart", [(0, A)]); s = await last()
        check("A press", s["b"] == bits("A"))
        await touch(cdp, "touchMove", [(0, B)]); s = await last()
        check("slide A -> B", s["b"] == bits("B"))
        await touch(cdp, "touchEnd", []); s = await last()
        check("release", s["b"] == 0)
        mid = ((A[0] + B[0]) / 2, (A[1] + B[1]) / 2)
        await touch(cdp, "touchStart", [(0, mid)]); s = await last()
        check("between A and B presses both", s["b"] == bits("A", "B"))
        await touch(cdp, "touchEnd", [])

        # left stick, floating: start then drag right to the edge
        lz = await pg.locator("#leftZone").bounding_box()
        st = (lz["x"] + 120, lz["y"] + 150)
        await touch(cdp, "touchStart", [(1, st)])
        await touch(cdp, "touchMove", [(1, (st[0] + 300, st[1]))]); s = await last()
        check("stick full right", s["lx"] > 0.99 and abs(s["ly"]) < 0.01)
        await touch(cdp, "touchMove", [(1, (st[0] + 180, st[1]))]); s = await last()
        check("pull back from past the edge responds at once", s["lx"] < 0.2)
        await touch(cdp, "touchEnd", []); await touch(cdp, "touchStart", [(1, st)])
        await touch(cdp, "touchMove", [(1, (st[0], st[1] - 300))]); s = await last()
        check("stick up gives +y (Xbox)", s["ly"] > 0.99)
        # hold stick + press A simultaneously (multi-touch)
        await touch(cdp, "touchMove", [(1, (st[0], st[1] - 300)), (2, A)]); await touch(cdp, "touchStart", [(1, (st[0], st[1] - 300)), (2, A)]); s = await last()
        check("multi-touch stick + A", s["b"] == bits("A") and s["ly"] > 0.99)
        await touch(cdp, "touchEnd", []); s = await last()
        check("all released", s["b"] == 0 and s["lx"] == 0 and s["ly"] == 0)

        # D-pad mode via settings
        await pg.click("#gear"); await pg.click('[data-opt="mover"] [data-v="dpad"]'); await pg.click("#closeSettings"); await pg.wait_for_timeout(300)
        d = await pg.locator(".dpad.big").bounding_box(); c = center(d)
        await touch(cdp, "touchStart", [(3, (c[0] + d["width"] * .4, c[1] + d["height"] * .4))]); s = await last()
        check("D-pad diagonal down-right", s["b"] == bits("DOWN", "RIGHT"))
        await touch(cdp, "touchMove", [(3, (c[0] - d["width"] * .4, c[1]))]); s = await last()
        check("D-pad slide to left", s["b"] == bits("LEFT"))
        await touch(cdp, "touchEnd", [])

        # Analog trigger
        await pg.click("#gear"); await pg.click('input[data-opt="analog"]'); await pg.click("#closeSettings")
        rt = center(await pg.locator('[data-trigger="rt"]').bounding_box())
        await touch(cdp, "touchStart", [(4, rt)]); s = await last()
        check("analog RT starts light", 0.3 < s["rt"] < 0.4)
        await touch(cdp, "touchMove", [(4, (rt[0], rt[1] + 80))]); s = await last()
        check("analog RT drag down = full", s["rt"] > 0.99)
        await touch(cdp, "touchEnd", [])
        await pg.screenshot(path="/tmp/v2_dpad.png")

        # Phone locked mid-hold: everything releases and the stick accepts a new finger afterwards
        await touch(cdp, "touchStart", [(7, c)])
        await pg.evaluate("() => { Object.defineProperty(document, 'hidden', {value: true, configurable: true}); document.dispatchEvent(new Event('visibilitychange')); Object.defineProperty(document, 'hidden', {value: false, configurable: true}); }")
        s = await last(); check("lock releases D-pad", s["b"] == 0)
        await touch(cdp, "touchStart", [(8, (c[0], c[1] - d["height"] * .4))]); s = await last()
        check("D-pad works again after unlock", s["b"] == bits("UP"))
        await touch(cdp, "touchEnd", [])

        # Watchdog: kill the page's keepalive while holding A -> server resets
        await touch(cdp, "touchStart", [(5, A)]); await asyncio.sleep(0.2)
        await pg.evaluate("() => { const id = setInterval(()=>{}, 9e9); for (let i = 0; i <= id; i++) clearInterval(i); }")
        await asyncio.sleep(0.9)
        check("watchdog releases stuck input", LOG[-1][1] == "RESET")
        check("no page errors", not errors); print(errors)

        # Latency: time from touch dispatch to backend apply, 40 samples
        await pg.close(); await asyncio.sleep(0.8)
        pg = await ctx.new_page()
        await pg.goto(pp.phone_url("127.0.0.1")); await pg.click("#joinBtn"); await pg.wait_for_timeout(500)
        cdp = await ctx.new_cdp_session(pg)
        lat = []
        for i in range(40):
            n = len(LOG); t0 = time.perf_counter()
            await touch(cdp, "touchStart" if i % 2 == 0 else "touchEnd", [(6, A)] if i % 2 == 0 else [])
            while len(LOG) == n: await asyncio.sleep(0.0005)
            lat.append((LOG[n][0] - t0) * 1000); await asyncio.sleep(0.03)
        lat.sort(); print(f"touch -> controller update: median {lat[20]:.1f} ms, worst {lat[-1]:.1f} ms (localhost, includes browser input pipeline)")
        await b.close()
    await runner.cleanup()
    print("ALL PASS" if ok else "SOME FAILED")
asyncio.run(main())
