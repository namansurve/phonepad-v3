"""Writes the version from server.py into the Windows file details (version_info.txt)
and prints it, so build.bat and the GitHub build use one version number."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "server.py"), encoding="utf-8") as f:
    version = re.search(r'^VERSION = "(\d+\.\d+\.\d+)"', f.read(), re.M).group(1)
a, b, c = version.split(".")
path = os.path.join(ROOT, "packaging", "version_info.txt")
with open(path, encoding="utf-8") as f:
    text = f.read()
text = re.sub(r"filevers=\([^)]*\)", f"filevers=({a}, {b}, {c}, 0)", text)
text = re.sub(r"prodvers=\([^)]*\)", f"prodvers=({a}, {b}, {c}, 0)", text)
text = re.sub(r"'(FileVersion|ProductVersion)', '[^']*'", lambda m: f"'{m.group(1)}', '{version}'", text)
with open(path, "w", encoding="utf-8") as f:
    f.write(text)
print(version)
