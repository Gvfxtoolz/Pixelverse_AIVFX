"""Where a request really goes. Consent is decided from the address, never from a provider's name or label.

Only `localhost` and loopback addresses (127.x.x.x, ::1) count as this computer. Everything else counts as leaving it,
including this computer's own network name: names are not looked up, because the answer could change after the check."""
import ipaddress
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from pvcore import PVError


def _parts(url):
    url = str(url)
    try:
        u = urlsplit(url)
        host, port = u.hostname, u.port
    except ValueError:
        host = None
    # Python and other programs can disagree about odd addresses, so those are refused rather than guessed.
    if not host or u.scheme not in ("http", "https") or "@" in u.netloc or "\\" in url or any(ord(c) <= 32 for c in url):
        raise PVError("that service address is not valid; use http://host:port or https://host, without a user name or spaces")
    return u.scheme, host, port


def origin(url):
    scheme, host, port = _parts(url)
    if port == {"http": 80, "https": 443}[scheme]:
        port = None
    return f"{scheme}://" + (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")


def on_this_computer(url):
    host = _parts(url)[1]
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class _KeepKeysHome(urllib.request.HTTPRedirectHandler):
    """Python repeats every header after a redirect, API keys included. Another scheme, host or port gets none of them."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        try:
            same = origin(new.full_url) == origin(req.full_url)
        except PVError:
            raise urllib.error.HTTPError(req.full_url, code, "redirected to an address that is not valid", headers, fp) from None
        if not same:
            new.headers.clear()
        return new


def open_url(req, timeout):
    """urlopen (certificates are checked as usual), except that credentials stay with the origin they were meant for
    and a system proxy never carries a request meant for this computer to another one."""
    handlers = [_KeepKeysHome] + ([urllib.request.ProxyHandler({})] if on_this_computer(req.full_url) else [])
    return urllib.request.build_opener(*handlers).open(req, timeout=timeout)
