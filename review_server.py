"""Local director review page. Binds to 127.0.0.1 only. All state lives in shots/<shot>/review/state.json,
so closing the page or the server loses nothing: start it again and carry on."""
import http.server
import json
import mimetypes
import os
import re
import socketserver
import webbrowser

import pvcore as C
from pvcore import PVError

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PixelVerse review</title><style>
:root{--bg:#14161a;--panel:#1d2026;--line:#2c313a;--fg:#e8eaee;--dim:#98a0ad;--ok:#4cc38a;--warn:#f0b34a;--bad:#ef6a6a;--acc:#6aa8ff}
@media (prefers-color-scheme:light){:root{--bg:#f3f4f6;--panel:#fff;--line:#d9dce2;--fg:#17191d;--dim:#5b6372;--ok:#1d8a57;--warn:#a86b00;--bad:#c63b3b;--acc:#2563c9}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,Segoe UI,sans-serif}
header{display:flex;gap:16px;align-items:center;flex-wrap:wrap;padding:12px 20px;border-bottom:1px solid var(--line)}
h1{font-size:16px;margin:0}main{display:grid;grid-template-columns:minmax(0,1fr) 360px;gap:16px;padding:16px 20px}
@media(max-width:980px){main{grid-template-columns:1fr}}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:12px}
.vids{display:grid;grid-template-columns:1fr 1fr;gap:10px}.vids.one{grid-template-columns:1fr}
video{width:100%;background:#000;border-radius:6px}.cap{color:var(--dim);font-size:12px;margin:4px 0 6px}
.bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:10px}
button,select,input,textarea{font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:6px 10px}
button{cursor:pointer}button:hover:not(:disabled){border-color:var(--acc)}button:disabled{opacity:.45;cursor:not-allowed}
button.go{background:var(--ok);color:#06140c;border-color:var(--ok);font-weight:600}
.badge{padding:2px 8px;border-radius:99px;border:1px solid var(--line);font-size:12px}
.approved{color:var(--ok);border-color:var(--ok)}.awaiting_review,.no_preview,.blocked{color:var(--warn);border-color:var(--warn)}
.reopened,.stale_preview,.missing{color:var(--bad);border-color:var(--bad)}
label{display:block;color:var(--dim);font-size:12px;margin:8px 0 3px}textarea,input[type=text]{width:100%}
.note{border-top:1px solid var(--line);padding:8px 0}.note small{color:var(--dim)}.mono{font-family:ui-monospace,Consolas,monospace}
h2{font-size:13px;margin:0 0 8px;color:var(--dim);text-transform:uppercase;letter-spacing:.06em}
#msg{min-height:1.4em}.err{color:var(--bad)}.okm{color:var(--ok)}
</style></head><body>
<header><h1 id="title">PixelVerse review</h1><span id="ver"></span><span id="g1" class="badge"></span><span id="g2" class="badge"></span>
<span id="rel" class="badge"></span><span id="msg"></span></header>
<main><section>
 <div class="panel"><div class="bar" style="margin:0 0 10px"><label style="margin:0">Version</label><select id="vsel"></select>
  <label style="margin:0">Compare with</label><select id="psel"></select><span class="cap" id="what"></span></div>
 <div class="vids" id="vids"><div><div class="cap" id="capA"></div><video id="A" controls muted playsinline preload="auto"></video></div>
 <div id="boxB"><div class="cap" id="capB"></div><video id="B" controls muted playsinline preload="auto"></video></div></div>
 <div class="bar"><button id="bk">&#9664; frame</button><button id="pl">Play / pause</button><button id="fw">frame &#9654;</button>
  <span>frame <b id="fr" class="mono">-</b> of <span id="tot" class="mono"></span></span>
  <button id="set">Use as note start</button><button id="setend">Use as note end</button></div>
  <div class="cap">Both players are locked together. The frame number is also burned into the picture.</div></div>
 <div class="panel" style="margin-top:16px"><h2>Look preview (AI)</h2><div id="lookbox" class="cap">No look preview for this version yet.</div></div>
</section><aside>
 <div class="panel"><h2>Add a revision note</h2>
  <div class="bar" style="margin:0"><div><label>First frame</label><input id="f0" type="text" size="5"></div><div><label>Last frame</label><input id="f1" type="text" size="5"></div></div>
  <label>Note</label><textarea id="txt" rows="4" placeholder="Keep the camera and timing, reduce the fog so the entrance stays visible"></textarea>
  <label>Elements this note allows to change</label><div id="chg" class="bar" style="margin:0"></div>
  <label>Your name</label><input id="by" type="text"><div class="bar"><button id="addn">Save note</button></div></div>
 <div class="panel" style="margin-top:16px"><h2>Decision</h2><div id="why" class="cap"></div>
  <div class="bar"><button id="ap1" class="go">Approve scene</button><button id="ap2" class="go">Approve AI look</button></div>
  <div class="cap">Approval is stored against the exact .blend and preview file shown here. If either changes, the review reopens.</div></div>
 <div class="panel" style="margin-top:16px"><h2>Notes</h2><div id="notes"></div></div>
</aside></main>
<script>
const $=id=>document.getElementById(id);let S=null,cur=null,prev=null,lock=false;
const GROUPS=["timing","lights","geometry","materials","render","camera"];
$("chg").innerHTML=GROUPS.map(g=>`<label style="display:inline-flex;gap:4px;margin:0"><input type="checkbox" value="${g}">${g}</label>`).join("");
try{$("by").value=localStorage.getItem("pv_by")||""}catch(e){}
async function api(p,b){const r=await fetch(p,b?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)}:{});const j=await r.json();if(!r.ok)throw new Error(j.error||r.statusText);return j}
function say(t,bad){$("msg").textContent=t;$("msg").className=bad?"err":"okm"}
const fps=()=>S.fps, f0=()=>S.frame_start;
function frameNow(){return Math.min(S.frame_end,f0()+Math.floor($("A").currentTime*fps()+1e-6))}
function seek(f){const t=(f-f0()+0.5)/fps();$("A").currentTime=t;if(!$("boxB").hidden)$("B").currentTime=t}
async function load(keep){S=await api("/api/status");const vs=S.versions;if(!cur||!vs.find(v=>v.version===cur))cur=vs[vs.length-1].version;
 $("title").textContent="PixelVerse review - "+S.shot;$("tot").textContent=S.frame_start+"-"+S.frame_end;
 $("vsel").innerHTML=vs.map(v=>`<option ${v.version===cur?"selected":""}>${v.version}</option>`).join("");render()}
function render(){const v=S.versions.find(v=>v.version===cur),g=v.gates;
 const i=S.versions.findIndex(x=>x.version===cur);const prevs=S.versions.slice(0,i).map(x=>x.version);if(!prevs.includes(prev))prev=prevs[prevs.length-1]||"";
 $("psel").innerHTML='<option value="">(none)</option>'+prevs.map(p=>`<option ${p===prev?"selected":""}>${p}</option>`).join("");
 $("ver").textContent=cur;$("g1").textContent="scene: "+g.scene.state;$("g1").className="badge "+g.scene.state;
 $("g2").textContent="look: "+g.look.state;$("g2").className="badge "+g.look.state;
 $("rel").textContent=g.released?"RELEASED for final render":"not released";$("rel").className="badge "+(g.released?"approved":"awaiting_review");
 const pm=g.scene.preview,A=$("A"),B=$("B");
 if(pm){const u="/media/"+pm.movie+"?v="+pm.sha256.slice(0,12);if(!A.src.endsWith(u))A.src=u;$("capA").textContent=cur+" blockout  -  "+pm.frames+" frames, "+pm.size.join("x")}
 else{A.removeAttribute("src");$("capA").textContent=cur+": no blockout rendered yet (python pv.py blockout "+S.shot+" "+cur+")"}
 const pp=prev&&S.versions.find(x=>x.version===prev).gates.scene.preview;
 $("boxB").hidden=!pp;$("vids").className="vids"+(pp?"":" one");
 if(pp){const u="/media/"+pp.movie+"?v="+pp.sha256.slice(0,12);if(!B.src.endsWith(u))B.src=u;$("capB").textContent=prev+" blockout (previous)"}
 const lk=g.look;$("lookbox").innerHTML=lk.preview?`<video controls muted playsinline preload="auto" style="max-width:640px" src="/media/${lk.preview.movie}?v=${lk.preview.sha256.slice(0,12)}"></video><div class="cap">${lk.id} - ${lk.preview.frames} frames, ${lk.preview.size.join("x")} (AI native size) - seed ${lk.preview.settings.seed}</div>`:(lk.state==="blocked"?"Locked until the scene is approved.":"No look preview for this version yet.");
 $("what").textContent=v.route||"";
 const why=[];if(g.open_notes)why.push(g.open_notes+" open note(s) must be resolved first.");if(g.scene.detail)why.push(g.scene.detail);if(g.look.detail&&g.look.state!=="blocked")why.push(g.look.detail);
 $("why").textContent=why.join(" ")||(g.released?"Both approvals match the files on disk.":"");
 const ok1=["awaiting_review","reopened"].includes(g.scene.state),ok2=["awaiting_review","reopened"].includes(g.look.state);
 $("ap1").disabled=!ok1||g.open_notes>0;$("ap2").disabled=!ok2||g.open_notes>0;
 const ns=S.notes.filter(n=>n.version===cur||v.addresses.includes(n.id));
 $("notes").innerHTML=ns.length?ns.map(n=>`<div class="note"><b>${n.id}</b> <span class="badge ${n.status==="open"?"awaiting_review":"approved"}">${n.status}</span> <small>${n.version} frames ${n.frame_start}-${n.frame_end} - ${n.by}</small><div>${esc(n.text)}</div>${n.change.length?`<small>may change: ${n.change.join(", ")}</small>`:"<small>nothing else may change</small>"}${n.status==="open"?` <button data-r="${n.id}">Mark addressed</button>`:`<small> in ${n.resolved_in}</small>`}</div>`).join(""):'<div class="cap">No notes yet.</div>';
 document.querySelectorAll("[data-r]").forEach(b=>b.onclick=async()=>{const to=prompt("Addressed in which version?",S.versions[S.versions.length-1].version);if(to)try{await api("/api/resolve",{id:b.dataset.r,in:to});say("saved");load()}catch(e){say(e.message,1)}});
}
const esc=s=>s.replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
$("vsel").onchange=e=>{cur=e.target.value;render()};$("psel").onchange=e=>{prev=e.target.value;render()};
const A=$("A"),B=$("B");
A.addEventListener("timeupdate",()=>{$("fr").textContent=frameNow();if(!$("boxB").hidden&&Math.abs(B.currentTime-A.currentTime)>0.05)B.currentTime=A.currentTime});
A.addEventListener("play",()=>{if(!$("boxB").hidden)B.play()});A.addEventListener("pause",()=>{B.pause()});
$("pl").onclick=()=>A.paused?A.play():A.pause();
$("bk").onclick=()=>{A.pause();seek(Math.max(S.frame_start,frameNow()-1))};$("fw").onclick=()=>{A.pause();seek(Math.min(S.frame_end,frameNow()+1))};
$("set").onclick=()=>{$("f0").value=frameNow();if(!$("f1").value)$("f1").value=frameNow()};$("setend").onclick=()=>{$("f1").value=frameNow()};
$("addn").onclick=async()=>{try{localStorage.setItem("pv_by",$("by").value)}catch(e){}
 const a=$("f0").value||frameNow(),b=$("f1").value||a;
 try{const r=await api("/api/note",{version:cur,frames:a+"-"+b,text:$("txt").value,by:$("by").value||"director",change:[...document.querySelectorAll("#chg input:checked")].map(x=>x.value)});$("txt").value="";say("saved "+r.id);load()}catch(e){say(e.message,1)}};
for(const[id,gate]of[["ap1","scene"],["ap2","look"]])$(id).onclick=async()=>{const by=$("by").value.trim();if(!by){say("enter your name first",1);return}
 if(!confirm("Approve the "+gate+" gate for "+cur+" as "+by+"?"))return;try{await api("/api/approve",{version:cur,gate,by});say("approved");load()}catch(e){say(e.message,1)}};
load().catch(e=>say(e.message,1));setInterval(()=>load().catch(()=>{}),15000);
</script></body></html>"""


def status_json(shot):
    st = C.load_state(shot)
    s = C.shot_settings(shot)
    vs = []
    for v in C.versions(shot):
        info = st["versions"].get(v, {})
        vd = C.ver_dir(shot, v)
        vs.append({"version": v, "route": info.get("route"), "addresses": info.get("addresses", []), "gates": C.gate_status(shot, v, st),
                   "renders": st["renders"].get(v, {}), "warnings": info.get("import_warnings", []),
                   "has": {"inspect": os.path.exists(os.path.join(vd, "inspect.json")),
                           "verify_sample": os.path.exists(os.path.join(vd, "exr_sample", "verify_report.json")),
                           "guides_preview": os.path.exists(os.path.join(vd, "guides_preview", "guides.json")),
                           "guides_sample": os.path.exists(os.path.join(vd, "guides_sample", "guides.json"))}})
    return {"shot": shot, "fps": s["fps"], "frame_start": s["frame_start"], "frame_end": s["frame_end"],
            "versions": vs, "notes": st["notes"], "events": st["events"][-20:]}


def make_handler(shot, port):
    root = os.path.realpath(C.shot_dir(shot))
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json", extra=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _host_ok(self):
            if self.headers.get("Host") not in hosts:
                self._send(403, {"error": "bad host"})
                return False
            o = self.headers.get("Origin")
            if o and o not in {f"http://{h}" for h in hosts}:
                self._send(403, {"error": "bad origin"})
                return False
            return True

        def do_GET(self):
            if not self._host_ok():
                return
            path = self.path.split("?")[0]
            if path == "/":
                return self._send(200, PAGE, "text/html; charset=utf-8")
            if path == "/api/status":
                return self._send(200, status_json(shot))
            if path.startswith("/media/"):
                return self._media(path[7:])
            self._send(404, {"error": "not found"})

        def _media(self, rel):
            from urllib.parse import unquote
            p = os.path.realpath(os.path.join(root, unquote(rel)))
            if not (p == root or p.startswith(root + os.sep)) or not os.path.isfile(p):
                return self._send(404, {"error": "not found"})
            size = os.path.getsize(p)
            ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
            start, end, code = 0, size - 1, 200
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                code = 206
            n = end - start + 1
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(n))
            if code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with open(p, "rb") as f:
                f.seek(start)
                left = n
                while left > 0:
                    b = f.read(min(1 << 20, left))
                    if not b:
                        break
                    try:
                        self.wfile.write(b)
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    left -= len(b)

        def do_POST(self):
            if not self._host_ok():
                return
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                return self._send(415, {"error": "json only"})
            try:
                d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if self.path == "/api/note":
                    return self._send(200, {"id": C.add_note(shot, d["version"], d["frames"], d["text"], d.get("change", []), str(d.get("by", "director"))[:80])})
                if self.path == "/api/approve":
                    r = C.approve(shot, d["version"], d["gate"], str(d.get("by", ""))[:80])
                    return self._send(200, {"ok": True, "approval": r})
                if self.path == "/api/resolve":
                    C.resolve_note(shot, d["id"], d["in"])
                    return self._send(200, {"ok": True})
                self._send(404, {"error": "not found"})
            except (PVError, KeyError, ValueError) as e:
                self._send(400, {"error": str(e) or "bad request"})

    return H


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def serve(shot, port=8765, open_browser=False):
    if not C.versions(shot):
        raise PVError(f"{shot} has no versions yet")
    srv = Server(("127.0.0.1", port), make_handler(shot, port))
    url = f"http://127.0.0.1:{port}/"
    print(f"[pv] review page for {shot}: {url}   (Ctrl+C to stop; everything is saved in {C.state_path(shot)})")
    if open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[pv] stopped")
