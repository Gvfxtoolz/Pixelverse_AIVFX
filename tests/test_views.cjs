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
  play() { return Promise.resolve(); }
  pause() {}
  getContext() { return this.pen ||= {pictures:[],words:[],save(){},restore(){},beginPath(){},rect(){},clip(){},fillRect(){},measureText:()=>({width:9}),fillText(t){this.words.push(t);},drawImage(...a){this.pictures.push(a.length>5?a:[a[0],0,0,a[3],a[4]]);}}; }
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
  createImageBitmap:async()=>({width:1920,height:1080,close(){}}), performance, requestAnimationFrame(){},
  fetch:async (url,options)=>(sent.push([url,options.body && JSON.parse(options.body),options.cache]),{ok:true,blob:async()=>({}),json:async()=>url.startsWith("/api/cloud-manifest/")?{guide_video:{file:"guide_depth.mp4",bytes:2e6}}:url==="/api/overview"?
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
  Object.assign(globalThis,{locate,absent,place,readNumber,minutes});
`,sandbox);
process.exitCode = 1;                                // a check that never finishes must not look like a pass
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

  sandbox.location.hash = "#/home";
  // Rough edit intake: every row waits for a named person, and the shots page shows what holds a shot back.
  const kinds = {face:"Hero face touch-up",full_cg:"Full CG replacement"};
  const cut = (id,extra) => ({id,start:(id-1)*10,end:id*10,number:"",description:"",requirement:"",treatments:null,given:null,split:false,filled:"",status:"draft",by:"",flags:[],...extra});
  const intake = (rows,changes=null) => ({id:"E001",path:"D:/edit/SQ010.mov",status:"draft",error:"",frames:20,fps:"24",size:[64,36],timecode:"",cuts:{by:"picture"},list:[],issues:["Numbers skipped"],rows,changes});
  const planned = extra => ({uid:"S001",number:"010/A",shot:null,exists:false,description:"Lab",requirement:"",treatments:null,parts:[[0,10]],plates:[],pending:[],warnings:[],
    frames:{count:10,measured:10,given:null,basis:"measured from edit",confirmed:null},...extra});
  const sequence = extra => ({id:"SQ010",name:"Lab",rev:4,treatments:["full_cg"],active:null,reel:"R01",reels:[{id:"R01",name:"Reel 1"}],kinds,shots:[],omitted:[],edits:[],history:[],intake:null,...extra});
  const draw = (q,busy=[]) => { const el=new Element("div"); sandbox.views.sequence.draw(el,{q,busy},"SQ010"); return el; };
  const waitingRows = draw(sequence({intake:intake([cut(1,{number:"010/A",filled:"list order",flags:["12 frames given, the cut has 10"]}),cut(2,{status:"confirmed",number:"020",by:"Sup"})])}));
  assert.match(waitingRows.text,/1 of 2 rows still need a person's decision/); assert.match(waitingRows.text,/filled in list order, check the picture/);
  assert.match(waitingRows.text,/12 frames given/); assert.equal(button(waitingRows,"Create the shots"),null);
  button(waitingRows,"Continue confirming").onclick();
  const dialog = nodes["#modal"], asked = () => sent.filter(([url])=>url==="/api/sequences");
  assert.match(dialog.text,/Cut 1 of 2/); assert.equal(find(dialog,e=>e.placeholder==="exactly as burned in").value,"010/A");
  await button(dialog,"Confirm").onclick();
  assert.equal(asked().length,0);                    // no name, nothing sent
  find(dialog,e=>e.placeholder==="your name").value="Sup";
  await button(dialog,"Confirm").onclick();
  const row = asked()[0][1];
  assert.equal(row.action,"row_save"); assert.equal(row.rev,4); assert.equal(row.row,1); assert.equal(row.by,"Sup"); assert.equal(row.number,"010/A"); assert.equal(row.treatments,null);
  // Text typed over an older version stays refused, however often Save is pressed.
  const answer = sandbox.fetch;
  sandbox.fetch = async (url,options) => { const r = await answer(url,options), b = options.body && JSON.parse(options.body);
    return url==="/api/sequences" && b ? {ok:b.rev===9,statusText:"",json:async()=>({error:"this sequence was changed elsewhere"})} : url.startsWith("/api/sequence?") ? {ok:true,json:async()=>sequence({rev:9})} : r; };
  const older = draw(sequence({shots:[planned()]})), before = asked().length;
  button(older,"Change…").onclick(); await settle();
  find(dialog,e=>e.placeholder==="your name").value="Sup";
  for (const press of [1,2,3]) { await button(dialog,"Save").onclick(); assert.equal(dialog.hidden,false); assert.equal(asked().length,before+press); }
  assert.deepEqual(asked().slice(before).map(([,b])=>b.rev),[4,4,4]);
  sandbox.fetch = answer;
  const change = {added:["010/A"],returned:[],removed:["050"],moved:[],retimed:[],redescribed:[],unchanged:3};
  const decided = draw(sequence({active:"E001",intake:intake([cut(1,{status:"confirmed"})],change)}));
  assert.match(decided.text,/No longer in the edit: 050/); assert.match(decided.text,/Unchanged: 3/); assert.ok(button(decided,"Use this edit"));
  const list = draw(sequence({shots:[planned(),planned({uid:"S002",number:"020",shot:"SH020",exists:true,pending:[{what:"retimed",from:"E002"}],frames:{count:8,given:8,measured:8,basis:"given, matches the edit",confirmed:{by:"Sup"}}})],omitted:[planned({number:"030"})]}));
  assert.match(list.text,/10 {2,}not confirmed/); assert.match(list.text,/retimed \(E002\)/); assert.match(list.text,/no longer in the edit/); assert.match(list.text,/not linked/);
  const film = new Element("div");
  sandbox.views.sequences.draw(film,{treatments:kinds,reels:[{id:"R01",name:"Reel 1",sequences:[{id:"SQ010",name:"Lab",treatments:["face"],shots:7,unconfirmed:2,to_review:0,omitted:0,intake:null},{id:"SQ020",name:"record cannot be read",broken:true}]}]});
  const reading = {id:"SQ030",name:"",treatments:[],shots:0,unconfirmed:0,to_review:0,omitted:0,intake:{id:"E001",status:"reading",rows:0,left:0}};
  for (const [busy,says] of [[["Read rough edit  SQ030 E001"],/reading the edit/],[["Read rough edit  SQ030 E002"],/the edit has not been read/]]) {
    const el = new Element("div"); sandbox.views.sequences.draw(el,{treatments:kinds,reels:[{id:"R01",name:"Reel 1",sequences:[reading]}],busy}); assert.match(el.text,says);
  }
  assert.match(film.text,/2 without a confirmed frame range/); assert.match(film.text,/record cannot be read/);
  const v5 = version("v005"), heldPage = new Element("div");
  v5.gates = {open_notes:1,released:false,scene:{state:"approved"},look:{state:"approved"},sequence:{id:"SQ010",name:"Lab",number:"010/A",description:"Lab",requirement:"",frames:{count:10},holds:["frame range not confirmed"]}};
  sandbox.views.shot.draw(heldPage,{S:{versions:[v5],notes:[],frame_start:1,frame_end:48,fps:24},jobs:[],plans:[]},"T5");
  assert.match(heldPage.text,/Held back from final render: frame range not confirmed/); assert.match(heldPage.text,/The sequence still holds this shot back/);
  assert.match(heldPage.text,/renders 48 frames, the sequence has 10/); assert.match(heldPage.text,/Both gates are already approved/); assert.equal(button(heldPage,"Start…").disabled,"");

  // Attempts: the reason goes out with the request, and stopped work is shown as time without a result.
  const rec = extra => ({id:"a",shot:"T6",type:"look",version:"v006",round:"r",provider:"p",place:"gpu",reason:"note",why:"N003",by:"Sup",asked:"2026-12-26T10:00:00Z",status:"done",minutes:7.6,result:"v006-look001",error:"",later:true,...extra});
  const totals = {attempts:3,status:{done:1,cancelled:1,lost:1,refused:1},later:2,reasons:{note:1,none:1},gpu_minutes:12.5,wasted_minutes:4.9,other_minutes:0};
  const v6 = version("v006"), spent = new Element("div"); v6.has.guides_preview = true; v6.gates.scene.state = "approved";
  sandbox.views.variants.draw(spent,{S:{versions:[v6]},P:[{id:"p",name:"P",local:true}],jobs:[],attempts:{rows:[rec(),rec({status:"lost",minutes:4.9,error:"it stopped"}),rec({status:"refused",minutes:null})],totals,unrecorded:2}},"T6");
  assert.match(spent.text,/3 attempts/); assert.match(spent.text,/12\.5 min on this computer/); assert.match(spent.text,/4\.9 min of it without a result/); assert.match(spent.text,/2 after the first round: 1 review note, 1 not given/);
  assert.match(spent.text,/2 earlier look\(s\) were made before/); assert.match(spent.text,/not started/); assert.match(spent.text,/N003/);
  find(spent,e=>e["aria-label"]==="Reason").value="check"; find(spent,e=>e["aria-label"]==="Reason details").value="flicker"; find(spent,e=>e.id==="v-prov").value="p";
  const runs = queued().length; await button(spent,"Generate").onclick();
  const withReason = queued()[runs][1]; assert.equal(withReason.reason,"check"); assert.equal(withReason.why,"flicker");
  const spentHere = new Element("div"); sandbox.views.sequence.draw(spentHere,{q:sequence(),busy:[],attempts:{totals,shots:{T6:totals}}},"SQ010");
  assert.match(spentHere.text,/T6/); assert.match(spentHere.text,/After the first round/);

  const cloudOnly = new Element("div");
  sandbox.views.variants.draw(cloudOnly,{S:{versions:[v6]},P:[],jobs:[],attempts:{rows:[rec({place:"cloud",status:"failed",minutes:2})],totals:{...totals,gpu_minutes:0,wasted_minutes:0,other_minutes:2,other_wasted_minutes:2},unrecorded:0}},"T7");
  assert.doesNotMatch(cloudOnly.text,/on this computer/); assert.match(cloudOnly.text,/2\.0 min waiting for other services , 2\.0 min of it without a result/);
  // A final render that lacks a name keeps its dialog, with the reason in it, and starts nothing.
  const free = new Element("div"), v8 = version("v008"), finals = () => sent.filter(([url,b])=>url==="/api/run" && b.action==="final");
  v8.gates = {open_notes:0,released:true,scene:{state:"approved"},look:{state:"approved"}};
  sandbox.views.shot.draw(free,{S:{versions:[v8],notes:[],frame_start:1,frame_end:48,fps:24},jobs:[],plans:[]},"T8");
  button(free,"Start…").onclick(); find(dialog,e=>e.type==="checkbox").checked = true; find(dialog,e=>e["aria-label"]==="Reason").value = "fault";
  find(dialog,e=>e.placeholder==="your name").value = "";
  await button(dialog,"Start").onclick();
  assert.equal(finals().length,0); assert.equal(dialog.hidden,false); assert.equal(find(dialog,e=>e["aria-label"]==="Reason").value,"fault");
  find(dialog,e=>e.placeholder==="your name").value = "Sup"; await button(dialog,"Start").onclick();
  assert.equal(finals()[0][1].reason,"fault"); assert.equal(finals()[0][1].by,"Sup");

  // Before and after: the right frame of the right shot at every cut, and never a picture under another frame's number.
  const okSide = more => ({state:"ok",why:"",id:"i1",have:4,holes:[],size:[1920,1080],label:"v001-look001",notes:[],...more}), noSide = why => okSide({state:"gap",why,id:"",have:0,size:null,label:""});
  const shotRow = (n,start,count,more) => ({uid:"S00"+n,number:"0"+n+"0",shot:null,start,count,a:okSide({have:count}),b:okSide({have:count}),flags:[],preview:{state:"ready",name:"S00"+n+"-plate-look-x",error:""},...more});
  const movieLine = {id:"SQ010",name:"Lab",rev:7,fps:[24,1],lead:13,a:"plate",b:"look",frames:13,sources:{plate:"Original plate",look:"Newest AI look"},shots:[shotRow(1,0,4),
    shotRow(2,4,3,{a:noSide("no plate registered"),b:noSide("no AI look for v001"),preview:{state:"none",name:"n",error:""}}),
    shotRow(3,7,6,{b:okSide({have:4,holes:[1],notes:["has 4 frames, the shot needs 6"]}),flags:["frame count not confirmed"]})]};
  const hit = at => { const {s,i} = sandbox.locate(movieLine.shots,at); return s.number+"/"+i; };
  assert.deepEqual([0,3,4,6,7,12,99].map(hit),["010/0","010/3","020/0","020/2","030/0","030/5","030/5"]);
  assert.equal(sandbox.absent(movieLine.shots[2].b,1),"this frame is missing"); assert.match(sandbox.absent(movieLine.shots[2].b,4),/no frame 5: it has 4/); assert.equal(sandbox.absent(movieLine.shots[2].b,3),"");
  assert.deepEqual([...sandbox.place(960,540,1000,540)],[20,0,960,540]);
  assert.deepEqual([...sandbox.place(4000,2000,1000,500,{cx:.5,cy:.5,zoom:1})],[-1500,-750,4000,2000]);      // 1:1, not shrunk to fit
  const bits = n => [...n.toString(2).padStart(16,"0")].flatMap(b=>[b==="1"?238:14,0,0,255]);
  assert.deepEqual([0,1,2,47,255,256,40000].map(n=>sandbox.readNumber(bits(n))),[0,1,2,47,255,256,40000]);
  const seen = new Element("div"); sandbox.views.review.draw(seen,{q:movieLine,busy:0},"SQ010");
  const player = sandbox.keep["review|SQ010"], P = player.P, pen = player.canvas.getContext(); player.canvas.width = 1000; player.canvas.height = 281;
  assert.match(seen.text,/2 of 3 shots incomplete or outdated/); assert.match(seen.text,/Before: no plate registered/); assert.match(seen.text,/frame count not confirmed/); assert.equal(button(seen,"Approve"),null);
  const drawn = () => { pen.pictures.length = 0; pen.words.length = 0; player.draw(); return [pen.pictures.length,pen.words.join("|")]; };
  player.move(2); let [pictures,words] = drawn();
  assert.equal(pictures,0); assert.match(words,/Loading/);                       // frame 3 is not on screen yet, so nothing is shown under its number
  assert.equal(player.decks[0].video.currentTime,15.5/24); player.decks[0].frame = 2; [pictures] = drawn(); assert.equal(pictures,2);
  assert.equal(pen.pictures[0][2],0); assert.equal(pen.pictures[1][2],540);      // before from the top half, after from the bottom half
  assert.match(player.decks[1].url,/^$/); player.move(5); [pictures,words] = drawn(); assert.equal(pictures,0); assert.match(words,/no plate registered/); assert.match(words,/no AI look/);
  assert.match(player.decks[1].url,/S003-plate-look-x\.mp4/);                     // the next shot is loaded before its cut
  player.move(8); assert.match(player.decks[0].url,/S003/); player.decks[0].frame = 1; [pictures,words] = drawn(); assert.equal(pictures,1); assert.match(words,/this frame is missing/);
  assert.match(seen.text,/030 · frame 2 of 6 · sequence 9 of 13/);
  // Pixels come from the original of exactly this frame, and are dropped when the frame or the source changes.
  await player.checkPixels(); await settle();
  const originals = sent.map(([url])=>url).filter(url=>url.startsWith("/sequence-pixel/"));
  assert.equal(originals.length,1); assert.match(originals[0],/^\/sequence-pixel\/SQ010\/S003\/plate\/1\?v=i1&/);
  P.zoom = 1; drawn(); assert.equal(pen.pictures.length,1); assert.deepEqual(pen.pictures[0].slice(3),[1920,1080]); assert.equal(pen.imageSmoothingEnabled,false);
  player.update({...movieLine,shots:movieLine.shots.map(s=>s.uid==="S003"?{...s,a:okSide({have:6,id:"i2"})}:s)}); assert.equal(P.pixels,null); assert.equal(P.at,8);
  // A longer plate asks where the shot starts; the answer names the plate and the version of the sequence on screen.
  const longPlate = {...movieLine,shots:[shotRow(1,0,4,{a:{...noSide("the plate has 9 frames, the shot 4: say which plate frame the shot starts on"),plate:{id:"PL01",first:1001,last:1009,start:null}}})],frames:4};
  const ask = new Element("div"); sandbox.views.review.draw(ask,{q:longPlate,busy:0},"SQ010"); button(ask,"Set first frame").onclick();
  find(dialog,e=>e.type==="number").value = "1003"; find(dialog,e=>e.placeholder==="your name").value = "Sup"; await button(dialog,"Save").onclick();
  const begun = asked().at(-1)[1]; assert.deepEqual([begun.action,begun.plate,begun.frame,begun.rev,begun.uid],["plate_start","PL01",1003,7,"S001"]);
  sandbox.location.hash = "#/home";

  assert.deepEqual([null,0,0.03,7.6].map(sandbox.minutes),["—","0 min","under 1 min","7.6 min"]);
  // Repeat requests must not wait for each other in the browser.
  assert.ok(sent.length); assert.ok(sent.every(([,,cache])=>cache==="no-store"));
  process.exitCode = 0;
  console.log("PASS offline view contracts for workspace, plan, history, Bridge, stock, records, setup, page loading, approval, references, upload consent, gate texts, sequence intake, attempts, and before and after");
});
