"""Turn the API-format graphs into drag-and-drop ComfyUI workflows, using ComfyUI's own frontend.

The graph is loaded into the real frontend (headless Chromium via Playwright), laid out, grouped,
documented with a Note node, serialised by the frontend itself, then RELOADED in a fresh page and
converted back to an API prompt; the result must equal the source API graph or this script fails.

Needs a running ComfyUI (default http://127.0.0.1:8188) and `pip install playwright`.
usage: python make_ui_workflow.py [--url http://127.0.0.1:8188]
"""
import argparse
import asyncio
import json
import os
import sys

from playwright.async_api import async_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_workflow as B  # noqa: E402

LAYOUT_VACE = {
    "pos": {"1": (0, 40), "2": (0, 200), "3": (0, 360), "4": (440, 40), "5": (440, 170), "6": (440, 430),
            "10": (900, 40), "11": (900, 190), "12": (900, 300), "13": (900, 450), "14": (900, 560), "15": (900, 680),
            "20": (1360, 40), "21": (1800, 40), "22": (2240, 40), "23": (2240, 170), "24": (2240, 270),
            "25": (2680, 40), "26": (2680, 190), "27": (2680, 520)},
    "size": {"1": (380, 90), "2": (380, 110), "3": (380, 70), "4": (380, 70), "5": (420, 230), "6": (420, 200),
             "10": (400, 100), "11": (400, 90), "12": (400, 100), "13": (400, 90), "14": (400, 70), "15": (400, 330),
             "20": (400, 330), "21": (400, 290), "22": (400, 90), "23": (400, 70), "24": (400, 100),
             "25": (380, 80), "26": (380, 130), "27": (380, 300)},
    "groups": [("1  Models (core nodes, fp8 cast on load)", 0, 0, 840, 460),
               ("2  Guides rendered from Blender (pv.py uploads these)", 880, 0, 440, 1030),
               ("3  Conditioning and sampling", 1340, 0, 880, 440),
               ("4  Decode, trim padding, save", 2220, 0, 840, 860)],
    "note": ("PixelVerse - Wan2.1 VACE video-to-video\n"
             "- guide_video: fixed-range inverse depth (near = white). mask: white = AI may regenerate.\n"
             "- length must be 4n+1 (49 for a 48-frame shot). ImageFromBatch length = real frame count.\n"
             "- Wan-native sizes, multiples of 16: 848x480 (preview), 1280x720 (final).\n"
             "- denoise stays 1.0: VACE generates from the guide. Use 'strength' on the VACE node for guide adherence.\n"
             "- Reference image optional: bypass the LoadImage node (Ctrl+B) to run without one.\n"
             "- Seed is fixed on purpose; change it only to make a new look version.", (0, -190, 840, 150)),
}
LAYOUT_UP = {
    "pos": {"1": (0, 40), "2": (440, 40), "3": (440, 190), "4": (880, 40), "5": (1320, 40), "6": (1760, 40)},
    "size": {"1": (400, 100), "2": (380, 90), "3": (380, 70), "4": (400, 70), "5": (400, 150), "6": (400, 300)},
    "groups": [("Upscale AI frames to delivery size (per-frame model: check shimmer on the real shot)", 0, 0, 2200, 400)],
    "note": ("PixelVerse - 4K delivery upscale\n- Per-frame upscaler: it can shimmer on fine texture. Judge on the real shot; "
             "a video-aware upscaler is the upgrade path.\n- Final size comes from ImageScale (lanczos).", (0, -190, 1200, 120)),
}

LOAD_JS = """async ({api, name}) => { await app.loadApiJson(api, name); return app.graph._nodes.length; }"""
LAYOUT_JS = """({layout}) => {
  const g = app.graph;
  for (const [id,[x,y]] of Object.entries(layout.pos)) { const n = g.getNodeById(+id); if (n) n.pos = [x,y]; }
  for (const [id,[w,h]] of Object.entries(layout.size)) { const n = g.getNodeById(+id); if (n) n.size = [w,h]; }
  for (const [t,x,y,w,h] of layout.groups) { const gr = new LiteGraph.LGraphGroup(t); gr.bounding = [x,y,w,h]; g.add(gr); }
  const note = LiteGraph.createNode('Note');
  note.pos = [layout.note[1], layout.note[2]]; note.size = [layout.note[3], layout.note[4]];
  note.widgets[0].value = layout.note[0]; g.add(note);
  return JSON.stringify(g.serialize());
}"""
BACK_JS = """async ({wf}) => { await app.loadGraphData(JSON.parse(wf)); const p = await app.graphToPrompt(); return p.output; }"""


def normalise(prompt):
    out = {}
    for k, v in prompt.items():
        out[str(k)] = {"class_type": v["class_type"],
                       "inputs": {i: (list(x[:1]) + [x[1]] if isinstance(x, list) else x) for i, x in v["inputs"].items()}}
    return out


def diff(a, b):
    bad = []
    for k in sorted(set(a) | set(b)):
        if k not in a or k not in b:
            bad.append(f"node {k} only in {'api' if k in a else 'roundtrip'}")
            continue
        if a[k]["class_type"] != b[k]["class_type"]:
            bad.append(f"node {k} class {a[k]['class_type']} != {b[k]['class_type']}")
        for i in sorted(set(a[k]["inputs"]) | set(b[k]["inputs"])):
            x, y = a[k]["inputs"].get(i, "<absent>"), b[k]["inputs"].get(i, "<absent>")
            if isinstance(x, list):
                x = [str(x[0]), x[1]]
            if isinstance(y, list):
                y = [str(y[0]), y[1]]
            if isinstance(x, float) or isinstance(y, float):
                same = (not isinstance(x, str) and not isinstance(y, str)) and abs(float(x) - float(y)) < 1e-9
            else:
                same = x == y
            if not same:
                bad.append(f"node {k} input {i}: api={x!r} roundtrip={y!r}")
    return bad


async def run(url):
    jobs = [
        ("pv_wan_vace_v2v", B.vace_graph({"reference_image": "example.png"}), LAYOUT_VACE),
        ("pv_upscale_4k", B.upscale_graph(), LAYOUT_UP),
    ]
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        results = []
        for name, api, layout in jobs:
            page = await browser.new_page(viewport={"width": 1700, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)[:300]))
            await page.goto(url, wait_until="domcontentloaded")
            await page.wait_for_function("() => !!(window.app && window.app.graph && window.LiteGraph)", timeout=60000)
            await page.wait_for_timeout(1500)
            n = await page.evaluate(LOAD_JS, {"api": api, "name": name})
            wf = await page.evaluate(LAYOUT_JS, {"layout": layout})
            await page.close()
            # fresh page: load the saved workflow exactly as a user would, convert back to an API prompt
            page2 = await browser.new_page(viewport={"width": 1700, "height": 1000})
            page2.on("pageerror", lambda e: errors.append(str(e)[:300]))
            await page2.goto(url, wait_until="domcontentloaded")
            await page2.wait_for_function("() => !!(window.app && window.app.graph && window.LiteGraph)", timeout=60000)
            await page2.wait_for_timeout(1500)
            back = await page2.evaluate(BACK_JS, {"wf": wf})
            await page2.close()
            problems = diff(normalise(api), normalise(back))
            data = json.loads(wf)
            path = os.path.join(HERE, name + ".workflow.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1, ensure_ascii=False)
            with open(os.path.join(HERE, name + ".api.json"), "w", encoding="utf-8") as f:
                json.dump(api, f, indent=2, ensure_ascii=False)
            print(f"{name}: {n} nodes created, {len(data['nodes'])} in saved workflow (incl. note), "
                  f"{len(data.get('groups', []))} groups, round-trip differences: {len(problems)}, page errors: {len(errors)}")
            for pr in problems[:12]:
                print("   DIFF", pr)
            for e in errors[:3]:
                print("   PAGEERR", e)
            results.append(not problems)
        await browser.close()
    return all(results)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8188")
    ns = ap.parse_args()
    sys.exit(0 if asyncio.run(run(ns.url)) else 1)
