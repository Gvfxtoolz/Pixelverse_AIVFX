"""Minimal ComfyUI API client (standard library only).

  upload(path)            copy a file into ComfyUI's input folder through the server
  queue(graph)            POST /prompt (server validates the graph first)
  wait(prompt_id)         poll /history until finished, return the history entry
  stop(prompt_id)         remove or interrupt this client's own work, and nothing else
  download(entry, dir)    fetch every output file the run produced
  missing_models(graph)   compare graph model names with what the server actually lists
"""
import http.client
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


def lock(path):
    """Take a lock that the system gives back when this process ends, however it ends. None if another process has it."""
    fd = os.open(path, os.O_CREAT | os.O_RDWR)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except OSError:
        os.close(fd)
        return None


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
    RESEND = 5.0             # seconds before a running prompt is asked to stop again
    OUTAGE = 60.0            # seconds without an answer before a look is given up
    ANSWER = 10.0            # seconds to wait for one answer about the progress
    MISSING = 3              # looks at the queue and the history before a prompt counts as gone
    UNSEEN = 5.0             # seconds to look for a prompt whose sending was cut off

    def __init__(self, url="http://127.0.0.1:8188", timeout=60, client_id=None):
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.held = None
        self.client_id = client_id or str(uuid.uuid4())     # ComfyUI keeps it with every prompt, so our own work can be recognised

    # ------------------------------------------------------------------ plumbing
    def _req(self, path, data=None, headers=None, method=None, timeout=None):
        try:
            destination.origin(self.url)
        except PVError as e:
            raise ComfyError(str(e)) from None
        req = urllib.request.Request(self.url + path, data=data, headers=headers or {}, method=method)
        try:
            with destination.open_url(req, timeout or self.timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            raise ComfyError(f"HTTP {e.code} on {path}: {body[:4000]}") from None
        except urllib.error.URLError as e:
            raise ComfyError(f"cannot reach ComfyUI at {self.url} ({e.reason}). Start ComfyUI first.") from None

    def _json(self, path, payload=None, timeout=None):
        if payload is None:
            return json.loads(self._req(path, timeout=timeout))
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
    def _note(self, **more):
        """Tell Studio's queue which work in ComfyUI is ours, so that it can stop it if this process is ended."""
        path = os.environ.get("PV_COMFY_NOTE")
        if path:
            if self.held is None:
                self.held = lock(path + ".lock")            # shows that this process is alive, also after Studio was ended by force
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"url": self.url, "client_id": self.client_id, **more}, f)
            os.replace(path + ".tmp", path)

    def _over(self):
        path = os.environ.get("PV_COMFY_NOTE")
        if path and os.path.exists(path):
            os.remove(path)
        if self.held is not None:
            os.close(self.held)
            self.held = None
            try:
                os.remove(path + ".lock")
            except OSError:
                pass                                        # Studio is just looking at it, and removes it

    def queue(self, graph):
        self._note()                                        # before sending: this process may be ended at any moment
        try:
            res = self._json("/prompt", {"prompt": graph, "client_id": self.client_id})
        except ComfyError as e:
            if str(e).startswith("HTTP 4"):                 # refused, so nothing was queued
                self._over()
            raise
        if res.get("prompt_id"):
            self._note(prompt_id=res["prompt_id"])
        if res.get("node_errors"):
            raise ComfyError("graph rejected: " + json.dumps(res["node_errors"])[:3000])
        return res["prompt_id"]

    def stop(self, prompt_id=None, patience=60.0):
        """Remove this client's waiting prompts and interrupt its running one. True when none is left.

        The queue is read first, because older ComfyUI versions ignore the prompt_id and interrupt whatever runs."""
        def mine(items):
            return [i[1] for i in items or [] if isinstance(i, list) and len(i) > 1 and (
                i[1] == prompt_id or len(i) > 3 and isinstance(i[3], dict) and i[3].get("client_id") == self.client_id)]

        def post(path, body):
            self._req(path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        t0, seen, asked = time.monotonic(), bool(prompt_id), {}
        while True:
            q = self._json("/queue")
            running, waiting = mine(q.get("queue_running")), mine(q.get("queue_pending"))
            now = time.monotonic()
            for pid in running:
                if now - asked.get(pid, -1e9) >= self.RESEND:       # one sent just before a prompt starts is lost
                    post("/interrupt", {"prompt_id": pid})
                    asked[pid] = now
            if waiting:
                post("/queue", {"delete": waiting})
            if running or waiting:
                seen = True
            elif seen or now - t0 >= self.UNSEEN:
                return True
            if now - t0 >= patience:
                return False
            time.sleep(0.5)

    def wait(self, prompt_id, poll=2.0, timeout=None, on_tick=None):
        t0, missing, silent = time.time(), 0, None
        while True:
            entry, asked = None, time.monotonic()
            try:
                entry = self._json(f"/history/{prompt_id}", timeout=self.ANSWER).get(prompt_id)
                if entry is None:                           # then it must be waiting or running; it may move between the two questions
                    q = self._json("/queue", timeout=self.ANSWER)
                    there = any(i[1] == prompt_id for k in ("queue_running", "queue_pending") for i in q.get(k) or [])
                    missing = 0 if there else missing + 1
                silent = None
            except (ComfyError, OSError, http.client.HTTPException) as e:
                if str(e).startswith("HTTP "):
                    raise
                silent = silent or asked         # it may only be busy, or restarting
                if time.monotonic() - silent > self.OUTAGE:
                    raise PVError("ComfyUI stopped answering while it was making this; it was closed or cannot be reached") from None
            if missing >= self.MISSING:
                self._over()
                raise PVError("ComfyUI no longer has this work: it was deleted there, or ComfyUI was restarted. Ask for it again")
            if entry:
                st = entry.get("status", {})
                if st.get("status_str") == "error" or st.get("completed") or entry.get("outputs"):
                    self._over()
                if st.get("status_str") == "error":
                    if any(m[0] == "execution_interrupted" for m in st.get("messages", [])):
                        raise PVError("this was stopped in ComfyUI before it was finished")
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
