// Offline view contracts. No browser, native app, real shots or network calls.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ui = name => fs.readFileSync(path.join(__dirname, "../studio/ui",name),"utf8");

class Element {
  constructor(tag) { this.nodeType=1; this.tag=tag; this.dataset={}; this.children=[]; this.classList={toggle(){}}; }
  append(...kids) { this.children.push(...kids); }
  replaceChildren(...kids) { this.children=kids; }
  set innerHTML(value) { assert.equal(value,""); this.children=[]; }
  setAttribute(k,v) { this[k]=v; }
  removeAttribute(k) { delete this[k]; }
  addEventListener(k,v) { this["on"+k]=v; }
  get text() { return [this.textContent,...this.children.map(c=>c.text)].join(" "); }
}
const nodes = Object.fromEntries(Array.from(ui("index.html").matchAll(/id="([^"]+)"/g),m=>["#"+m[1],new Element(m[1])]));
const document = {
  querySelector:s=>nodes[s], querySelectorAll:()=>[],
  createElement:t=>new Element(t),
  createTextNode:textContent=>({text:textContent})
};
const sent = [];
const sandbox = {
  document, window:new Element("window"), location:{hash:"#/home",search:"?t=fixture"},
  sessionStorage:{setItem(){}}, URLSearchParams, setInterval(){}, setTimeout(){},
  fetch:async (url,options)=>(sent.push([url,options.body && JSON.parse(options.body),options.cache]),{ok:true,json:async()=>url.startsWith("/api/cloud-manifest/")?{guide_video:{file:"guide_depth.mp4",bytes:2e6}}:url==="/api/overview"?
    {workspace:"fixture",shots:[],jobs:{queued:0,running:0}}:url==="/api/records"?{backups:[]}:
    url==="/api/project/setup"?{project:{name:"Test",code:"TX"},workspace:"fixture",
      presets:{"Existing structure":[]},groups:{review:"Review"}}:[]})
};
const code = ui("app.js");
const find = (e,test) => test(e) ? e : (e.children||[]).reduce((hit,c)=>hit||find(c,test),null);
const button = (e,label) => find(e,x=>x.tag==="button" && x.text.includes(label));
const settle = () => new Promise(done=>setImmediate(done));
vm.runInNewContext(code+String.raw`
  globalThis.views=VIEWS;
  globalThis.card=planCard;
  globalThis.editor=editPlan;
  globalThis.records=manageRecords;
  globalThis.wizard=projectWizard;
  globalThis.render=render;
  globalThis.selected=SV;
  globalThis.keep=keep;
`,sandbox);
setImmediate(async ()=>{
  assert.match(nodes["#view"].text,/Save brief/);
  const brief={id:7,body:"Keep sign",route:"Hybrid",budget:"Offline",recorded:"2026-12-21"};
  const root = new Element("div");
  sandbox.views.home.draw(root,[brief]);
  assert.match(root.text,/Plan a shot/);
  sandbox.editor(brief,"T1","v001",null,"Artist");
  assert.match(nodes["#modal"].text,/Protected elements/);
  const card = sandbox.card([{...brief,tasks:[{done:false,label:"Review"}],protected:"Original sign"}],true);
  assert.match(card.text,/0\/1 tasks/);
  assert.match(card.text,/Original sign/);
  const base = {roots:{},total:1,available:true,message:"",offset:0,pageSize:24};
  for (const source of ["stock","bridge"]) {
    const v=new Element("div");
    sandbox.views.library.draw(v,{...base,source,items:[{name:"Smoke",path:"test"}]});
    assert.match(v.text,source==="stock"?/Play preview/:/Copy folders/);
  }
  const production = new Element("div");
  const setup = new Element("div");
  sandbox.views.setup.draw(setup,{c:{python_env:{},blender:{},ffmpeg:{},comfyui:{}}});
  assert.match(setup.text,/Link existing python.exe/);
  assert.match(setup.text,/Link existing ffmpeg.exe/);
  sandbox.views.production.draw(production,{project:{name:"Example",code:"EX"},shots:[],history:[]});
  assert.match(production.text,/Reports & backups/);
  await sandbox.records();
  assert.match(nodes["#modal"].text,/Export Excel/);
  assert.match(nodes["#modal"].text,/Recover a copy/);
  await sandbox.wizard();
  assert.match(nodes["#modal"].text,/Project details/);
  assert.match(nodes["#modal"].text,/fixture/);

  // While a page loads, nothing on the old page may be used and a late answer may not replace the new page.
  const view = nodes["#view"], waiting = {};
  sandbox.views.slow = {
    load:arg=>new Promise((resolve,reject)=>{waiting[arg]={resolve:()=>resolve({arg}),reject};}),
    draw:(v,data)=>v.append(sandbox.document.createTextNode("page "+data.arg))
  };
  const open = async arg => { sandbox.location.hash="#/slow/"+arg; sandbox.window.onhashchange(); await settle(); };
  await open("A"); waiting.A.resolve(); await settle();
  assert.match(view.text,/page A/); assert.equal(view.inert,false);
  await open("B");
  assert.equal(view.inert,true); assert.match(view.text,/Loading/); assert.doesNotMatch(view.text,/page A/);
  const lateB = waiting.B;
  await sandbox.render(false);                       // the 3-second refresh while B loads
  assert.equal(waiting.B,lateB); assert.equal(view.inert,true);
  await open("C"); lateB.resolve(); await settle();
  assert.equal(view.inert,true); assert.match(view.text,/Loading/);
  waiting.C.resolve(); await settle();
  assert.match(view.text,/page C/); assert.equal(view.inert,false);
  sandbox.render(true); await settle();              // same page, for example another version was picked
  assert.equal(view.inert,true);
  waiting.C.reject(new Error("offline")); await settle();
  assert.match(view.text,/offline/); assert.equal(view.inert,false);

  // The approval goes to the version named in the dialog, even if another one is picked meanwhile.
  const version = v => ({version:v,has:{},renders:{},addresses:[],gates:{open_notes:0,released:false,
    scene:{state:"awaiting_review",approval:{by:"Dir",ignored_notes:["N002"]}},look:{state:"blocked"}}});
  const shot = new Element("div");
  sandbox.selected.shot="T1"; sandbox.selected.ver="v001";
  sandbox.views.shot.draw(shot,{S:{versions:[version("v001"),version("v002")],notes:[],frame_start:1,frame_end:48,fps:24},jobs:[],plans:[]},"T1");
  assert.match(shot.text,/approved by Dir over open note\(s\): N002/);
  sandbox.keep.nby.value="Sup";
  button(shot,"Approve scene").onclick();
  assert.match(nodes["#modal"].text,/T1 v001 will be approved by Sup/);
  sandbox.selected.ver="v002"; sandbox.keep.nby.value="Other";
  await button(nodes["#modal"],"Approve").onclick();
  const approval = sent.find(([url])=>url==="/api/approve")[1];
  assert.equal(approval.version,"v001"); assert.equal(approval.by,"Sup");

  // Looks say which reference still they used, and old looks do not pretend to know.
  const still = new Element("div");
  const look = (id,extra) => ({id,movie:id+".mp4",movie_sha256:"0123456789abcdef",size:[8,8],provider:"p",current:true,settings:{seed:1,...extra}});
  const v2 = version("v002");
  v2.gates.look.variants=[look("a",{reference:{name:"lab.png",sha256:"feedfacecafe"}}),look("b",{reference:null}),look("c",{})];
  sandbox.views.variants.draw(still,{S:{versions:[v2]},P:[{id:"p",name:"P",local:true}],jobs:[]},"T1");
  assert.match(still.text,/reference still: lab.png \(feedface\)/);
  assert.match(still.text,/no reference still/); assert.match(still.text,/reference still: not recorded/);

  // A ComfyUI on another computer shows the address and files first, and the consent names that address.
  const far = new Element("div"), v3 = version("v003");
  v3.has.guides_preview = true; v3.gates.scene.state = "approved";
  sandbox.views.variants.draw(far,{S:{versions:[v3]},P:[{id:"far",name:"ComfyUI",type:"comfy_wan_vace",local:false,destination:"http://192.0.2.10:8188"}],jobs:[]},"T2");
  assert.match(far.text,/Other computer · ComfyUI/);
  find(far,e=>e.id==="v-prov").value="far"; find(far,e=>e.id==="v-by").value="Sup";
  const queued = () => sent.filter(([url])=>url==="/api/variants");
  await button(far,"Generate").onclick();
  assert.equal(queued().length,0);
  assert.match(nodes["#modal"].text,/another computer/); assert.match(nodes["#modal"].text,/192\.0\.2\.10:8188/);
  assert.match(nodes["#modal"].text,/guide_depth\.mp4 \(2\.0 MB\)/); assert.match(nodes["#modal"].text,/not encrypted/);
  await button(nodes["#modal"],"Send and generate").onclick();
  assert.equal(queued().length,1);
  assert.equal(queued()[0][1].accept_cloud_upload,true); assert.equal(queued()[0][1].destination,"http://192.0.2.10:8188");

  // The shot page describes the gates as they are now.
  const page = (scene,look,notes,preview) => {
    const v4 = version("v004"), el = new Element("div");
    v4.gates = {open_notes:notes,released:scene==="approved" && look==="approved",scene:{state:scene},look:{state:look}};
    v4.renders = preview ? {preview:{frames:48,size:[960,540]}} : {};
    sandbox.views.shot.draw(el,{S:{versions:[v4],notes:[],frame_start:1,frame_end:48,fps:24},jobs:[],plans:[]},"T4");
    return el.text;
  };
  const blocked = /1 open note\(s\) must be resolved before approval/, remain = /1 open note\(s\) remain\. Both gates are already approved/;
  for (const [scene,look] of [["awaiting_review","blocked"],["approved","awaiting_review"],["reopened","blocked"]]) {
    assert.match(page(scene,look,1),blocked); assert.doesNotMatch(page(scene,look,1),remain);
  }
  assert.match(page("approved","approved",1),remain); assert.doesNotMatch(page("approved","approved",1),blocked);
  assert.doesNotMatch(page("approved","approved",0),/open note\(s\)/);
  assert.match(page("awaiting_review","blocked",0),/locked until gate 1/); assert.doesNotMatch(page("awaiting_review","blocked",0),/ready to render/);
  assert.match(page("approved","no_preview",0),/ready to render/); assert.doesNotMatch(page("approved","no_preview",0),/locked until gate 1/);
  assert.match(page("approved","no_preview",0,true),/48 frames 960×540/);

  // Repeat requests must not wait for each other in the browser.
  assert.ok(sent.length); assert.ok(sent.every(([,,cache])=>cache==="no-store"));
  console.log("PASS offline view contracts for workspace, plan, history, Bridge, stock, records, setup, page loading, approval, references, upload consent and gate texts");
});
