"""API keys for cloud providers. Stored per user, never inside the project or in pixelverse.toml.
Order: Windows Credential Manager (keyring package) -> Windows DPAPI (current user only) -> a 0600 file (non-Windows, with a warning)."""
import base64
import json
import os
import sys

SERVICE = "PixelVerseStudio"


def _file():
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    d = os.path.join(base, "PixelVerseStudio")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "secrets.json")


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    inb, outb = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(outb)):
        raise OSError("DPAPI call failed")
    try:
        return ctypes.string_at(outb.pbData, outb.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(outb.pbData)


def _load():
    try:
        return json.load(open(_file(), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(d):
    p = _file()
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


def backend():
    try:
        import keyring  # noqa
        return "windows-credential-manager/keyring"
    except Exception:
        return "windows-dpapi" if sys.platform == "win32" else "file (not encrypted - use a Windows PC for real keys)"


def set_secret(name, value):
    try:
        import keyring
        keyring.set_password(SERVICE, name, value)
        return
    except Exception:
        pass
    d = _load()
    d[name] = base64.b64encode(_dpapi(value.encode(), True)).decode() if sys.platform == "win32" else base64.b64encode(value.encode()).decode()
    _save(d)


def get_secret(name):
    try:
        import keyring
        v = keyring.get_password(SERVICE, name)
        if v:
            return v
    except Exception:
        pass
    raw = _load().get(name)
    if not raw:
        return None
    b = base64.b64decode(raw)
    return _dpapi(b, False).decode() if sys.platform == "win32" else b.decode()


def has_secret(name):
    return bool(get_secret(name))


def delete_secret(name):
    try:
        import keyring
        keyring.delete_password(SERVICE, name)
    except Exception:
        pass
    d = _load()
    d.pop(name, None)
    _save(d)
