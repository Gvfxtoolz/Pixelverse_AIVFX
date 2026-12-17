"""Resumable model downloader. Run:  python models_dl.py <ComfyUI models folder> <file names...>
Standard library only. Verifies size and, for Hugging Face LFS files, the SHA-256 the server advertises."""
import hashlib
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def table():
    sys.path.insert(0, os.path.dirname(HERE))
    from studio.connectors import MODELS
    return {m["name"]: m for m in MODELS}


def remote_sizes(models):
    out = []
    for m in models:
        req = urllib.request.Request(m["url"], method="HEAD")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                n = int(r.headers.get("Content-Length", 0))
                sha = (r.headers.get("X-Linked-ETag") or "").strip('"')
        except Exception as e:
            n, sha = 0, ""
        out.append({"name": m["name"], "folder": m["folder"], "url": m["url"], "bytes": n or int(m["approx_gb"] * 1e9),
                    "exact": bool(n), "sha256": sha if len(sha) == 64 else ""})
    return out


def download(m, dest_root):
    folder = os.path.join(dest_root, m["folder"])
    os.makedirs(folder, exist_ok=True)
    final, part = os.path.join(folder, m["name"]), os.path.join(folder, m["name"] + ".part")
    info = remote_sizes([m])[0]
    if os.path.exists(final) and (not info["exact"] or os.path.getsize(final) == info["bytes"]):
        print(f"{m['name']}: already complete", flush=True)
        return
    have = os.path.getsize(part) if os.path.exists(part) else 0
    req = urllib.request.Request(m["url"], headers={"Range": f"bytes={have}-"} if have else {})
    with urllib.request.urlopen(req, timeout=60) as r, open(part, "ab" if have and r.status == 206 else "wb") as f:
        if have and r.status != 206:
            have = 0
        total = info["bytes"]
        done, last = have, 0
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            done += len(b)
            if done - last > 50 << 20:
                last = done
                print(f"{m['name']}: {done / 1e9:.2f} / {total / 1e9:.2f} GB", flush=True)
    if info["exact"] and os.path.getsize(part) != info["bytes"]:
        sys.exit(f"{m['name']}: size mismatch ({os.path.getsize(part)} vs {info['bytes']}); run again to resume")
    if info["sha256"]:
        h = hashlib.sha256()
        with open(part, "rb") as f:
            for b in iter(lambda: f.read(1 << 22), b""):
                h.update(b)
        if h.hexdigest() != info["sha256"]:
            os.remove(part)
            sys.exit(f"{m['name']}: SHA-256 mismatch, file removed; run again")
        print(f"{m['name']}: SHA-256 verified", flush=True)
    os.replace(part, final)
    print(f"{m['name']}: done", flush=True)


if __name__ == "__main__":
    dest, names = sys.argv[1], sys.argv[2:]
    t = table()
    for n in names:
        if n not in t:
            sys.exit("unknown model " + n)
        download(t[n], dest)
