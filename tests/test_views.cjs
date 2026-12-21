// Offline view contracts. No browser, native app, real shots or network calls.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ui = name => fs.readFileSync(path.join(__dirname, "../studio/ui",name),"utf8");

class Element {
  constructor(tag) { this.nodeType=1; this.tag=tag; this.children=[]; this.classList={toggle(){}}; }
  append(...kids) { this.children.push(...kids); }
  replaceChildren(...kids) { this.children=kids; }
  set innerHTML(value) { assert.equal(value,""); this.children=[]; }
  setAttribute(k,v) { this[k]=v; }
  addEventListener(k,v) { this["on"+k]=v; }
  get text() { return [this.textContent,...this.children.map(c=>c.text)].join(" "); }
}
const nodes = Object.fromEntries(Array.from(ui("index.html").matchAll(/id="([^"]+)"/g),m=>["#"+m[1],new Element(m[1])]));
const document = {
  querySelector:s=>nodes[s], querySelectorAll:()=>[],
  createElement:t=>new Element(t),
  createTextNode:textContent=>({text:textContent})
};
const sandbox = {
  document, window:new Element("window"), location:{hash:"#/home",search:"?t=fixture"},
  sessionStorage:{setItem(){}}, URLSearchParams, setInterval(){},
  fetch:async url=>({ok:true,json:async()=>url==="/api/overview"?
    {workspace:"fixture",shots:[],jobs:{queued:0,running:0}}:url==="/api/records"?{backups:[]}:
    url==="/api/project/setup"?{project:{name:"Test",code:"TX"},workspace:"fixture",
      presets:{"Existing structure":[]},groups:{review:"Review"}}:[]})
};
const code = ui("app.js");
vm.runInNewContext(code+String.raw`
  globalThis.views=VIEWS;
  globalThis.card=planCard;
  globalThis.editor=editPlan;
  globalThis.records=manageRecords;
  globalThis.wizard=projectWizard;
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
  console.log("PASS offline view contracts for workspace, plan, history, Bridge, stock, records and setup");
});
