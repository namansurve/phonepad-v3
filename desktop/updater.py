"""
PhonePad updates.

Checks GitHub for a newer PhonePad release. It never changes anything by itself:
the control room shows "Update now", and only that click downloads the installer.

Safety checks before anything runs:
  * Talks only to GitHub over HTTPS, with Windows' own certificate checks.
  * Downloads only from github.com release links of PhonePad's own repository.
  * The installer must match the SHA-256 fingerprint published in the same
    release (SHA256SUMS.txt), or it is deleted and nothing is installed.
  * The installer then asks Windows for permission (UAC) like any setup.
"""

import hashlib
import json
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.request
from urllib.parse import urlparse

log = logging.getLogger("phonepad")

API = "https://api.github.com/repos/{repo}/releases/latest"
CHECK_EVERY = 24 * 3600          # seconds between checks while PhonePad stays open
FIRST_CHECK_DELAY = 20           # let PhonePad start first
TIMEOUT = 15
MAX_INSTALLER = 300 * 1024 * 1024
ALLOWED_HOSTS = {"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}


def parse_version(text):
    """'v3.10.2' -> (3, 10, 2). Returns None for anything else (pre-releases are ignored)."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (text or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(remote, local):
    r, l = parse_version(remote), parse_version(local)
    return bool(r and l and r > l)


def _get(url, accept="application/vnd.github+json"):
    req = urllib.request.Request(url, headers={"User-Agent": "PhonePad-updater", "Accept": accept})
    return urllib.request.urlopen(req, timeout=TIMEOUT)   # HTTPS, certificates checked


def _allowed(url, repo):
    u = urlparse(url)
    if u.scheme != "https" or u.hostname not in ALLOWED_HOSTS:
        return False
    # The first hop must be this repository's own release download.
    return u.hostname != "github.com" or u.path.lower().startswith(f"/{repo.lower()}/releases/download/")


class Updater:
    def __init__(self, pp, repo, version, data_dir, on_found=None, before_install=None):
        self.pp = pp                       # server.PhonePad: update state is shown in the control room
        self.repo = repo
        self.version = version
        self.dir = os.path.join(data_dir, "updates")
        self.on_found = on_found           # e.g. a tray notification
        self.before_install = before_install
        self.release = None
        self._lock = threading.Lock()

    # ----- checking -----
    def start(self):
        threading.Thread(target=self._loop, name="phonepad-updates", daemon=True).start()

    def _loop(self):
        time.sleep(FIRST_CHECK_DELAY)
        while True:
            try:
                self.check()
            except Exception as e:          # offline, GitHub down, rate limited: try again later
                log.info("update check skipped: %s", e)
            time.sleep(CHECK_EVERY)

    def check(self):
        with _get(API.format(repo=self.repo)) as r:
            rel = json.loads(r.read(1_000_000))
        tag = rel.get("tag_name", "")
        if rel.get("draft") or rel.get("prerelease") or not is_newer(tag, self.version):
            return False
        assets = {a.get("name"): a.get("browser_download_url") for a in rel.get("assets", [])}
        setup = next((n for n in assets if n and n.lower().endswith(".exe") and n.startswith("PhonePad-Setup")), None)
        if not setup or "SHA256SUMS.txt" not in assets:
            log.info("release %s has no installer or checksums yet", tag)
            return False
        known = self.pp.update
        if known and known.get("version") == tag.lstrip("v") and known.get("state") != "failed":
            return True                      # already offered (or the user said Later)
        self.release = {"setup_name": setup, "setup_url": assets[setup], "sums_url": assets["SHA256SUMS.txt"]}
        self.pp.update = {"version": tag.lstrip("v"), "url": rel.get("html_url", ""), "state": "available",
                          "error": None}
        log.info("update available: %s", tag)
        if self.on_found:
            self.on_found(tag.lstrip("v"))
        return True

    # ----- installing (only after the user clicks Update now) -----
    def install_async(self):
        if not self._lock.acquire(blocking=False):
            return                           # already running
        threading.Thread(target=self._install, name="phonepad-update-install", daemon=True).start()

    def _set(self, state, error=None):
        if self.pp.update:
            self.pp.update = {**self.pp.update, "state": state, "error": error}

    def _install(self):
        try:
            rel = self.release
            if not rel:
                raise RuntimeError("no update is ready")
            for url in (rel["setup_url"], rel["sums_url"]):
                if not _allowed(url, self.repo):
                    raise RuntimeError("the download link isn't from PhonePad's GitHub page")
            self._set("downloading")

            with _get(rel["sums_url"], accept="application/octet-stream") as r:
                sums = r.read(100_000).decode("utf-8", "replace")
            expected = None
            for line in sums.splitlines():
                parts = line.strip().split()
                if len(parts) == 2 and parts[1].lstrip("*") == rel["setup_name"]:
                    expected = parts[0].lower()
            if not expected or not re.fullmatch(r"[0-9a-f]{64}", expected):
                raise RuntimeError("the release has no fingerprint for its installer")

            os.makedirs(self.dir, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix="PhonePad-Setup-", suffix=".part", dir=self.dir)
            digest, size = hashlib.sha256(), 0
            with os.fdopen(fd, "wb") as f, _get(rel["setup_url"], accept="application/octet-stream") as r:
                if not _allowed(r.geturl(), self.repo):
                    raise RuntimeError("the download was redirected somewhere unexpected")
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_INSTALLER:
                        raise RuntimeError("the download is far bigger than expected")
                    digest.update(chunk)
                    f.write(chunk)
            if digest.hexdigest() != expected:
                os.remove(tmp)
                raise RuntimeError("the downloaded file didn't match its published fingerprint, so it was deleted")
            final = os.path.join(self.dir, rel["setup_name"])
            if os.path.exists(final):
                os.remove(final)
            os.replace(tmp, final)
            log.info("update %s downloaded and verified (sha256 %s)", rel["setup_name"], expected)

            self._set("installing")
            if self.before_install:
                self.before_install()
            # Inno Setup: show progress only, close and restart PhonePad by itself.
            subprocess.Popen([final, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                             close_fds=True)
        except Exception as e:
            log.exception("update failed")
            self._set("failed", str(e))
        finally:
            self._lock.release()

    def cleanup_old(self):
        """Remove installers left over from earlier updates."""
        try:
            for name in os.listdir(self.dir):
                if name.startswith("PhonePad-Setup-"):
                    os.remove(os.path.join(self.dir, name))
        except OSError:
            pass
