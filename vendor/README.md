# Vendored code

## vgamepad 0.2.0 (MIT, Yann Bouteiller)

Copied from the official PyPI source release so PhonePad never runs vgamepad's
`setup.py` (which launches an old driver installer during `pip install`).

- Source: https://pypi.org/project/vgamepad/0.2.0/ (`vgamepad-0.2.0.tar.gz`)
- SHA-256 of that file: `6ac247e6441e194a0277b46f6f9abc02d7995de5ed8dc495b67eddd214364a88`
- SHA-256 of `win/vigem/client/x64/ViGEmClient.dll`: `2bf0cb1d809039573c922737d298a1653d4dbc61408060ff45a9bcfde82e97d2`

Kept: `__init__.py`, `api.py`, `win/` (ctypes bindings) and the 64-bit ViGEmClient.dll.
Dropped: the Linux backend, the 32-bit DLL and the bundled ViGEmBus 1.17 MSI installers.
Changed: one line in `__init__.py`, so non-Windows imports raise a clear error.

To verify: download the release from PyPI, check its hash, and diff it against this folder.
