# PhonePad - phones as game controllers

Turn the phones in the room into Xbox controllers for your Windows PC. Couch co-op in Tekken, FC, racing games and platformers, with no extra controllers to buy. Android or iPhone, nothing to install on the phone.

- **Every phone is a full Xbox controller:** both sticks, D-pad, triggers, bumpers, A B X Y, View, Menu, Home, L3 and R3.
- **Up to 4 players.** No real controller? The first phone is Player 1, the next is Player 2. Plug in a real controller and phones take Players 2 to 4.
- **Fast:** about 2 ms from touch to controller. Mash as hard as you like, it never disconnects you.
- **Safe by design:** local network only, a secret QR code to join, and open source you can read. See [How PhonePad keeps you safe](#how-phonepad-keeps-you-safe).
- **Stays up to date:** when a new version is out, PhonePad asks before updating. Nothing changes without your click.

Made by [Naman Surve](https://github.com/namansurve) as a for-fun playground project. Looking for the original web-only version? See [phonepad-v2](https://github.com/namansurve/phonepad-v2).

---

## Install

1. Go to **[Releases](https://github.com/namansurve/phonepad-v3/releases/latest)** and download `PhonePad-Setup-x.y.z.exe`. Windows 10 or 11, 64-bit.
2. Run it. If Windows shows **"Windows protected your PC"**, click **More info**, then **Run anyway**. That warning appears for free apps without a paid code-signing certificate. Want to check the file first? See [Check your download](#check-your-download).
3. Windows asks for admin permission. That's only to install into Program Files, add a narrow firewall rule and install the controller driver. PhonePad itself always runs as you, never as admin.
4. Leave **Install the ViGEmBus controller driver** ticked if it's shown (it's hidden when you already have it).
5. Finish, and PhonePad starts. Next time, open it from the Start menu.

To uninstall: Windows Settings > Apps > PhonePad. That also removes its firewall rule. The ViGEmBus driver stays, since other apps can use it. Remove it separately under "Virtual Gamepad Emulation Bus" if you want.

## Play

1. Start PhonePad. The **control room** opens, and a PhonePad icon sits in the tray next to the clock.
2. Phones on the same Wi-Fi scan the **QR code** with their camera and tap **Join the game**. Or they type the address shown and the **6-digit join code**.
3. Each phone shows its player number and colour, the same number the game uses. The control room shows each player's device and lag.

Closing the control room window doesn't stop PhonePad. Reopen it from the tray icon. Right-click > **Quit PhonePad** stops it and disconnects every phone.

### Control room

- **Remove:** disconnects a phone and blocks it until you press New code or restart PhonePad.
- **Lock room:** players already in stay, nobody new can join. Lock it once everyone's in.
- **New code:** makes a new QR code and join code. The old ones stop working. Players already in stay.
- **Mode:** switch between Xbox controller and Keyboard. Phones reconnect by themselves.
- **Network picker:** appears if the PC is on more than one network, for example Wi-Fi plus Mobile hotspot.

### Set it up per game (gear icon on the phone)

| Game type | Settings |
|---|---|
| Tekken, Street Fighter, Mortal Kombat | Left side: **D-pad**. Keep **Combo presses** on: touch between two face buttons to press both, slide to change. |
| FC / football | Left side: **Stick**. Turn on **Full stick presses RT** to sprint at full tilt. |
| Racing | Turn on **Analog triggers**: touch RT lightly, drag down for full throttle. |
| Platformers and the rest | Defaults are fine. |

### Keeping lag low

PhonePad adds about 2 ms. The rest is Wi-Fi:

- **Best:** Windows Settings > Network > Mobile hotspot on, and connect the phones to it. Pick the hotspot address in the control room's network picker.
- Otherwise use 5 GHz Wi-Fi near the router, and turn off battery saver on the phones.
- The phone's status pill and the control room both show lag. Under 25 ms is green.

## Updates

PhonePad checks this GitHub page once a day while it's open. When there's a newer version, the control room shows **"PhonePad x.y.z is available"** with **Update now** and **Later**. Nothing is downloaded until you click Update now. Then PhonePad:

1. downloads the installer only from this repository's Releases page, over HTTPS,
2. checks it against the SHA-256 fingerprint published with the release, and deletes it if it doesn't match,
3. runs it (Windows asks for permission as usual), and restarts with your settings kept.

### Why it keeps working years later

- **Everything is packed inside the app.** Python and every library ship inside the installer at exact versions, so a newer Python (or none at all) on your PC can't break it.
- **A monthly health check** rebuilds and tests PhonePad on GitHub's newest Windows machine and on the newest Python. If something it depends on changes, an issue is opened automatically, the fix gets released, and every installed copy is offered the update.
- **One honest risk:** the virtual controller driver, ViGEmBus, was retired by its author in 2023. It still works on Windows 10 and 11. If a future Windows update ever breaks it, PhonePad's keyboard mode still works, and the controller part of the code is kept separate so it can be swapped out.

---

## How PhonePad keeps you safe

### The download

- **Open source.** Everything in the installer is built from this repository by GitHub Actions on a clean Windows machine. You can read the [build recipe](.github/workflows/release.yml) and every build log.
- **Every package is pinned to an exact version and fingerprint** (`packaging/*.lock`). If a file on the internet were swapped, the build stops.
- **The driver is the official ViGEmBus 1.22.0 release.** The build checks its SHA-256 against the value published in the winget and Chocolatey manifests, and checks its Windows digital signature.
- **No surprise installers.** The controller library (vgamepad, MIT licence) is included as source in `vendor/`, with its fingerprints in `vendor/README.md`.
- **Packed as a folder app, without UPX compression,** which antivirus tools flag far less often than single-file Python apps.
- **Installed in Program Files,** where other programs can't change it without admin rights. **Runs as a normal user.**
- **Narrow firewall rule:** only PhonePad.exe, only TCP ports 8765-8774, only from devices on your local network. The uninstaller removes it.

### While it's running

- **Local network only.** Requests from public internet addresses are refused, and the firewall blocks them too.
- **You must be invited.** A phone joins only with the secret room key inside the QR code (128-bit, new every launch) or the 6-digit join code. The key never shows up in logs, and the phone removes it from its address bar right away.
- **Guessing the code doesn't work.** After 5 wrong codes, that device is locked out for a minute.
- **Other websites can't connect.** Every connection must come from PhonePad's own page (Origin check, which blocks cross-site WebSocket hijacking) and use an IP address, not a hostname (which blocks DNS rebinding).
- **Host controls only work on the PC.** The control room answers only this PC and needs a secret host key made at each launch.
- **Mash-proof, not flood-friendly.** Button mashing never disconnects anyone. If a phone sends faster than any game can read (over 500 updates a second), PhonePad merges them and applies only the newest state, so no press or release is lost and the PC isn't overloaded. Messages over 1 KB are refused, and at most 8 phones can be half-joined at once, each with 3 seconds to prove itself.
- **Fail-safe input.** If a phone goes quiet for 0.6 seconds, its buttons are released, so no one gets stuck holding sprint.
- **Strict pages.** Content Security Policy, no third-party scripts or fonts, no framing, no caching.

### Honest limits

- **The connection isn't encrypted (HTTP).** Your Wi-Fi password protects it from outsiders, but someone already on the same Wi-Fi with the right tools could watch controller inputs. Don't host on public Wi-Fi.
- **ViGEmBus is retired** (see Updates). No security advisories are known for it, but it's a kernel driver. Uninstall it if you stop using PhonePad.
- **The app isn't code-signed,** so Windows SmartScreen warns the first time. That's why the fingerprints are published.
- **Keyboard mode presses real keys** in whatever window is active. Use it only while the game is open, and lock the room once everyone's in.
- **Anti-cheat:** some games (for example EA titles with EA anti-cheat) block virtual controllers. Use keyboard mode for those.

### Check your download

Every release lists `SHA256SUMS.txt`. In PowerShell, in your Downloads folder:

```powershell
Get-FileHash .\PhonePad-Setup-3.1.0.exe
```

The long code must match the one in `SHA256SUMS.txt`. Found a security problem? See [SECURITY.md](SECURITY.md).

---

## Keyboard mode keys

Bind these in the game's keyboard settings, or edit `KEYMAP` in `server.py`:

| Phone | Key | Phone | Key |
|---|---|---|---|
| Left stick / D-pad | W A S D | LB / RB | U / O |
| A / B / X / Y | K / L / J / I | LT / RT | C / Space |
| Right stick | Numpad 8 4 6 2 | Menu / View / Home | Esc / Tab / Enter |
| D-pad (in stick mode) | Arrow keys | L3 / R3 | Q / E |

## iPhone notes

- For full screen: Safari > Share > **Add to Home Screen**, then open PhonePad from the home screen.
- Vibration support depends on the iOS version.

## Troubleshooting

- **Phone can't open the page:** same Wi-Fi? On a hotspot, pick the hotspot address in the control room. Guest networks with "AP isolation" block devices from seeing each other.
- **"This link has expired":** someone pressed New code, or PhonePad restarted. Scan the new QR code.
- **Yellow "driver isn't working" banner:** click Install driver, follow it, then Check again.
- **Game doesn't react:** press Win+R, type `joy.cpl`. Phones should show up as Xbox 360 controllers.
- **Something else:** the log is at `%LOCALAPPDATA%\PhonePad\phonepad.log`. It never contains codes or keys. [Open an issue](https://github.com/namansurve/phonepad-v3/issues) with it.

---

## For developers

- **Run from source (Windows):** install Python 3.11+, then double-click `start-xbox.bat`.
- **Build the installer yourself:** double-click `build.bat`. Every download is hash-checked.
- **Release a new version:** change `VERSION` in `server.py`, commit, then push a matching tag (`git tag v3.1.1 && git push --tags`). GitHub builds and publishes the installer, and installed copies offer the update.
- **Tests:** `python tests/security.py` (attack and mashing checks, no Windows needed) and `python tests/e2e.py` (touch tests in a real browser, needs `pip install playwright` and `playwright install chromium`).

| File | What it is |
|---|---|
| `server.py` | the server: controllers, player slots, security, control room API |
| `static/index.html`, `static/host.html` | phone controller, control room |
| `desktop/phonepad_app.py`, `desktop/updater.py` | tray app, update checker |
| `vendor/vgamepad/` | controller library (MIT), see `vendor/README.md` |
| `packaging/` | hash-pinned locks, PyInstaller spec, driver check, Inno Setup script, CI build |
| `.github/workflows/` | release build and monthly health check |

## Licence

PhonePad is MIT licensed, see [LICENSE](LICENSE). It includes vgamepad (MIT) and installs ViGEmBus (BSD-3-Clause). Fonts: Big Shoulders Display and Barlow Semi Condensed (SIL Open Font License, see `static/fonts/`).
