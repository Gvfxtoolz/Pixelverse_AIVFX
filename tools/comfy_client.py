"""Minimal ComfyUI API client (standard library only).

  upload(path)            copy a file into ComfyUI's input folder through the server
  queue(graph)            POST /prompt (server validates the graph first)
  wait(prompt_id)         poll /history until finished, return the history entry
  download(entry, dir)    fetch every output file the run produced
  missing_models(graph)   compare graph model names with what the server actually lists
"""
import json
import mimetypes
import ntpath
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from pvcore import PVError
from studio import destination


class ComfyError(RuntimeError):
    pass


WINDOWS_DEVICES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    prefix + n for prefix in ("COM", "LPT") for n in "0123456789¹²³"
}


def output_name(item):
    folder = item.get("subfolder", "")
    name = item.get("filename")
    if not isinstance(folder, str) or not isinstance(name, str):
        raise ComfyError("Expected a ComfyUI output filename and optional subfolder")
    parts = (folder.replace("\\", "/").split("/") if folder else []) + [name]
    for part in parts:
        if (not part or part.endswith((".", " ")) or ntpath.isabs(part)
                or any(ord(c) < 32 or c in '<>:"|?*' for c in part)
                or part.split(".")[0].rstrip().upper() in WINDOWS_DEVICES
                or "/" in part or "\\" in part):
            raise ComfyError("Unsafe ComfyUI output path")
    return "_".join(parts)


class Comfy:
    def __init__(self, url="http://127.0.0.1:8188", timeout=60):
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.client_id = str(uuid.uuid4())

    # ------------------------------------------------------------------ plumbing
    def _req(self, path, data=None, headers=None, method=None):
        try:
            destination.origin(self.url)
        except PVError as e:
            raise ComfyError(str(e)) from None
        req = urllib.request.Request(self.url + path, data=data, headers=headers or {}, method=method)
        try:
            with destination.open_url(req, self.timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            raise ComfyError(f"HTTP {e.code} on {path}: {body[:4000]}") from None
        except urllib.error.URLError as e:
            raise ComfyError(f"cannot reach ComfyUI at {self.url} ({e.reason}). Start ComfyUI first.") from None

    def _json(self, path, payload=None):
        if payload is None:
            return json.loads(self._req(path))
        return json.loads(self._req(path, json.dumps(payload).encode(), {"Content-Type": "application/json"}))

    # ------------------------------------------------------------------ info
    def alive(self):
        try:
            self._req("/system_stats")
            return True
        except ComfyError:
            return False

    def system_stats(self):
        return self._json("/system_stats")

    def object_info(self, node=None):
        return self._json("/object_info" + (f"/{node}" if node else ""))

    def missing_models(self, graph):
        """List (node_id, class, input, value) whose value is not offered by the server's own list."""
        info = self.object_info()
        out = []
        for nid, node in graph.items():
            spec = info.get(node["class_type"])
            if not spec:
                out.append((nid, node["class_type"], "<node>", "node type not installed"))
                continue
            allin = {**spec["input"].get("required", {}), **spec["input"].get("optional", {})}
            for k, v in node["inputs"].items():
                if isinstance(v, list) or k not in allin:
                    continue
                t = allin[k][0]
                opts = t if isinstance(t, list) else (allin[k][1].get("options") if len(allin[k]) > 1 and isinstance(allin[k][1], dict) else None)
                if isinstance(opts, list) and opts and all(not isinstance(o, dict) for o in opts) and v not in opts:
                    out.append((nid, node["class_type"], k, v))
        return out

    # ------------------------------------------------------------------ files
    def upload(self, path, subfolder="", overwrite=True):
        name = os.path.basename(path)
        boundary = "----pv" + uuid.uuid4().hex
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        parts = []
        def field(k, v):
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        field("type", "input")
        field("overwrite", "true" if overwrite else "false")
        if subfolder:
            field("subfolder", subfolder)
        with open(path, "rb") as f:
            blob = f.read()
        parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
                      f"Content-Type: {ctype}\r\n\r\n").encode() + blob + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        res = json.loads(self._req("/upload/image", b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"}))
        return (res.get("subfolder", "") + "/" if res.get("subfolder") else "") + res["name"]

    # ------------------------------------------------------------------ run
    def queue(self, graph):
        res = self._json("/prompt", {"prompt": graph, "client_id": self.client_id})
        if res.get("node_errors"):
            raise ComfyError("graph rejected: " + json.dumps(res["node_errors"])[:3000])
        return res["prompt_id"]

    def wait(self, prompt_id, poll=2.0, timeout=None, on_tick=None):
        t0 = time.time()
        while True:
            hist = self._json(f"/history/{prompt_id}")
            if prompt_id in hist:
                entry = hist[prompt_id]
                st = entry.get("status", {})
                if st.get("status_str") == "error":
                    msgs = [m for m in st.get("messages", []) if m[0] == "execution_error"]
                    raise ComfyError("execution failed: " + (json.dumps(msgs[-1][1])[:3000] if msgs else "unknown"))
                if st.get("completed") or entry.get("outputs"):
                    return entry
            if timeout and time.time() - t0 > timeout:
                raise ComfyError("timed out waiting for ComfyUI")
            if on_tick:
                on_tick(time.time() - t0)
            time.sleep(poll)

    def download(self, entry, out_dir):
        os.makedirs(out_dir, exist_ok=True)
        got = []
        for nid, out in entry.get("outputs", {}).items():
            for kind in ("images", "videos", "gifs", "files"):
                for f in out.get(kind, []) or []:
                    if f.get("type") == "temp":
                        continue
                    dst = os.path.join(out_dir, output_name(f))
                    q = urllib.parse.urlencode({"filename": f["filename"], "subfolder": f.get("subfolder", ""), "type": f.get("type", "output")})
                    data = self._req("/view?" + q)
                    with open(dst, "xb") as fh:
                        fh.write(data)
                    got.append(dst)
        return sorted(got)
