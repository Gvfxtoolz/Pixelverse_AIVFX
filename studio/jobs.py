"""Job queue with parallel lanes. Every long task (blockout, EXR, guides, look variants, installs, hand-off renders)
is a subprocess with its own log file, so the UI never freezes and several outputs are produced at once.

Lanes limit what may run together, e.g. one Blender render at a time but three cloud variants side by side."""
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid

import pvcore as C

DEFAULT_LANES = {"blender": 1, "gpu": 1, "cloud": 3, "cpu": 2, "setup": 1, "service": 2}
LANE_OF = {"inspect": "cpu", "blockout": "blender", "exr": "blender", "verify": "cpu", "guides": "cpu", "final": "blender", "compare": "cpu"}


def frozen():
    return bool(getattr(sys, "frozen", False))


def cli_cmd(args):
    """Command that runs pv.py. In the installed app the exe itself is the interpreter: app.exe --cli <args>."""
    if frozen():
        return [sys.executable, "--cli"] + list(args)
    return [sys.executable, os.path.join(C.ROOT, "pv.py")] + list(args)


def script_cmd(path, args):
    """Run a stdlib-only helper script. In the installed app the exe runs it: app.exe --script <path> <args>."""
    return ([sys.executable, "--script", path] if frozen() else [sys.executable, path]) + [str(a) for a in args]


class Manager:
    def __init__(self, store_dir, lanes=None):
        self.dir = store_dir
        os.makedirs(os.path.join(store_dir, "logs"), exist_ok=True)
        self.path = os.path.join(store_dir, "jobs.json")
        self.lanes = dict(DEFAULT_LANES, **(lanes or {}))
        self.lock = threading.RLock()
        self.procs = {}
        self.ended = None        # called with every job that is over, however it ended
        self.hooks = {}          # name -> callable, run when a job with that "on_done" finishes OK
        self.jobs = {}
        try:
            for j in json.load(open(self.path, encoding="utf-8")):
                if j["status"] in ("running", "queued"):
                    j["status"], j["note"] = "interrupted", "the app was closed while this job was active; submit it again"
                self.jobs[j["id"]] = j
        except (OSError, ValueError):
            pass
        self._stop = False
        threading.Thread(target=self._loop, daemon=True).start()

    # -------------------------------------------------------- persistence
    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(list(self.jobs.values())[-500:], f, indent=1)
        os.replace(tmp, self.path)

    # -------------------------------------------------------- API
    def submit(self, title, argv, lane, shot=None, after=None, cmd=None, env=None):
        """argv = pv.py arguments (cmd=None) or a full command list (cmd=[...]) for installers and external tools."""
        with self.lock:
            jid = uuid.uuid4().hex[:8]
            self.jobs[jid] = {"id": jid, "title": title, "shot": shot, "lane": lane, "argv": argv, "cmd": cmd, "env": env or {},
                              "after": after or [], "status": "queued", "created": C.now(), "started": None, "ended": None,
                              "rc": None, "log": os.path.join(self.dir, "logs", jid + ".log")}
            self._save()
            return jid

    def submit_pv(self, title, args, shot=None, after=None):
        lane = LANE_OF.get(args[0], "cpu")
        if args[0] == "look":
            prov = args[args.index("--provider") + 1] if "--provider" in args else "comfy_wan_vace"
            from studio import providers as P
            # By type, not by address: a ComfyUI server works through one job at a time wherever it runs.
            lane = "cloud" if P.load_providers().get(prov, {}).get("type") == "cloud_http" else "gpu"
        return self.submit(title, [str(a) for a in args], lane, shot, after)

    def cancel(self, jid):
        with self.lock:
            j = self.jobs.get(jid)
            if not j:
                return False
            if j["status"] == "queued":
                j["status"], j["ended"] = "cancelled", C.now()
                self._over(j)
            elif j["status"] == "running" and jid in self.procs:
                p = self.procs[jid]
                j["status"] = "cancelled"
                try:
                    if sys.platform == "win32":
                        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
                    else:
                        os.killpg(os.getpgid(p.pid), signal.SIGTERM)
                except Exception:
                    p.terminate()
            self._save()
            return True

    def _over(self, j):
        try:
            if self.ended:
                self.ended(j)
        except Exception as e:                           # a record that cannot be written must not stop the queue
            print("could not close the attempt record:", e, file=sys.stderr)

    def list(self):
        with self.lock:
            return sorted(self.jobs.values(), key=lambda j: j["created"], reverse=True)

    def tail(self, jid, n=4000):
        j = self.jobs.get(jid)
        if not j or not os.path.exists(j["log"]):
            return ""
        with open(j["log"], "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - n))
            return f.read().decode("utf-8", "replace").replace("\r", "\n")

    def stop(self):
        self._stop = True
        for jid in list(self.procs):
            self.cancel(jid)

    # -------------------------------------------------------- scheduler
    def _running(self, lane):
        return sum(1 for j in self.jobs.values() if j["status"] == "running" and j["lane"] == lane)

    def _loop(self):
        while not self._stop:
            try:
                with self.lock:
                    for j in sorted(self.jobs.values(), key=lambda x: x["created"]):
                        if j["status"] != "queued":
                            continue
                        deps = [self.jobs.get(d) for d in j["after"]]
                        if any(d and d["status"] in ("failed", "cancelled", "interrupted") for d in deps):
                            j["status"], j["ended"], j["note"] = "cancelled", C.now(), "a job it depends on did not finish"
                            self._over(j)
                            continue
                        if any(d and d["status"] != "done" for d in deps):
                            continue
                        if self._running(j["lane"]) >= self.lanes.get(j["lane"], 1):
                            continue
                        j["status"], j["started"] = "running", C.now()
                        threading.Thread(target=self._run, args=(j["id"],), daemon=True).start()
                    self._save()
            except Exception as e:                       # the scheduler must not die
                print("scheduler error:", e, file=sys.stderr)
            time.sleep(0.4)

    def _run(self, jid):
        j = self.jobs[jid]
        cmd = j["cmd"] or cli_cmd(j["argv"])
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", PV_CONFIG=C.cfg()["_file"], **j["env"])
        kw = {"creationflags": 0x08000000} if sys.platform == "win32" else {"start_new_session": True}   # no console window
        try:
            with open(j["log"], "wb") as log:
                log.write((" ".join(map(str, cmd)) + "\n\n").encode())
                log.flush()
                p = subprocess.Popen([str(c) for c in cmd], stdout=log, stderr=subprocess.STDOUT, env=env, cwd=C.ROOT, **kw)
                self.procs[jid] = p
                rc = p.wait()
        except Exception as e:
            rc = -1
            with open(j["log"], "ab") as log:
                log.write(f"\ncould not start: {e}\n".encode())
        with self.lock:
            self.procs.pop(jid, None)
            if j["status"] != "cancelled":
                j["status"] = "done" if rc == 0 else "failed"
            j["rc"], j["ended"] = rc, C.now()
            self._save()
        self._over(j)
        if rc == 0 and j.get("on_done") in self.hooks:
            try:
                self.hooks[j["on_done"]]()
            except Exception as e:
                with open(j["log"], "ab") as log:
                    log.write(f"\npost-step failed: {e}\n".encode())
