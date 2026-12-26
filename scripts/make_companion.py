#!/usr/bin/env python3
"""Build a portable second-screen panel from a game profile. No game files needed."""
import argparse
import json
from pathlib import Path
import re
import zipfile

GAMES = Path(__file__).resolve().parents[1] / "dm/games"
BUTTONS = "A B X Y LS RS L R ZL ZR Plus Minus DLeft DUp DRight DDown".split()


def read_source(source, expected):
    """Read metadata only. Never transfer code, addresses, expressions or guest calls."""
    with zipfile.ZipFile(source) as z:
        def read(name):
            info = z.getinfo(name)
            if info.file_size > 4 << 20:
                raise ValueError(f"{name} too large")
            return json.loads(z.read(info))
        package = read("package.json")
        manifest = read("dualscreen/manifest.json")
    if not expected or package.get("title_id") != expected or manifest.get("title_id") != expected:
        raise ValueError("This profile does not match the source edition")
    return manifest


def portable_buttons(manifest):
    """Only unconditional, single-button taps can be replayed independently of the reader."""
    result = {}
    for key, action in manifest.get("actions", {}).items():
        if action.get("kind") != "button" or action.get("button") not in BUTTONS:
            continue
        if "enabled_bind" in action or action.get("repeat", 1) != 1:
            continue
        frames = action.get("frames", 5)
        if isinstance(frames, int) and 1 <= frames <= 600:
            result[key] = dict(kind="button", button=action["button"], frames=frames)
    return result


def instruments(spec, source):
    """Keep the original page's reading order. Render each verified field from the target HUD."""
    fields = spec["fields"]
    order = list(fields)
    if source is not None:
        page = next((p for p in source["pages"] if p["id"] == spec["page"]), None)
        if not page:
            raise ValueError("Missing source page")
        coords = {}
        for widget in page["widgets"]:
            key = widget.get("bind_text", widget.get("bind"))
            if widget.get("type") in ("value", "label") and key in fields:
                x, y = widget["rect"][:2]
                coords.setdefault(key, (y, x))
        missing = fields.keys() - coords.keys()
        if missing:
            raise ValueError("Unrecognised source layout, missing " + ", ".join(sorted(missing)))
        order.sort(key=coords.get)
    tiles = []
    cells = [fields[key] for key in order] + spec.get("extra", [])
    step = 1192 // len(cells)
    for i, (label, crop) in enumerate(cells):
        tiles.append([label, [36+i*step, 144, step-24, 268], crop])
    tiles.append([spec["detail"], [36, 432, 1168, 436], spec["focus"]])
    return {"tab": spec.get("tab", spec["page"].upper()), "tiles": tiles}


def panel(spec, source):
    original = portable_buttons(source or {})
    accent = spec["accent"]
    widgets = []
    actions = {}

    def add(kind, box, **props):
        widgets.append(dict(type=kind, rect=box, **props))

    def text(box, label, size, color="#ffffff", **props):
        add("label", box, text=label, text_scale=size, color=color, **props)

    def image(box, region, **props):
        x, y, w, h = region
        if not (0 <= x < x+w <= 1920 and 0 <= y < y+h <= 1080):
            raise ValueError("Crop outside the game picture")
        add("game_view", box, src_rect=[x/1920, y/1080, (x+w)/1920, (y+h)/1080], **props)

    pages = []
    views = spec.get("views")
    if views is None:
        box = [36, 144, 1168, 715]
        if "fields" in spec:
            first = instruments(spec, source)
            prompt = "TAP FOR STATS"
        else:
            first = {"tab": "FOCUS", "tiles": [["2×    /    DRAG TO PAN", box, spec["focus"]]]}
            prompt = "TAP TO MAGNIFY"
        views = [first, {"tab": "FULL VIEW", "tiles": [[prompt, box, [0, 0, 1920, 1080]]]}]
    for i, view in enumerate(views):
        widgets = []
        name = f"view{i}"
        actions[name] = dict(kind="page", page=f"view{(i+1) % len(views)}")
        for r in range(3):
            for c in range(3):
                if (r+c) % 2 == 0:
                    add("rect", [40+c*20, 43+r*20, 20, 20], bg=accent)
        text([132, 20, 788, 104], spec["name"], 6.7, align="left")
        text([938, 34, 266, 76], view["tab"] + "   ›", 4, accent, bg="#253044", pill=True, on_tap=name)
        for label, box, region in view["tiles"]:
            x, y, w, h = box
            add("rect", box, bg="#202b3d")
            add("rect", [x, y, 7, 58], bg=accent)
            text([x+22, y, w-38, 58], label, 3.6, "#e1e9fa", align="left")
            image([x, y+58, w, h-58], region, on_tap=name, pan=region == spec.get("focus"))
        keys = spec["buttons"]
        width = (1192 // len(keys)) - 24
        for k, (label, key) in enumerate(keys):
            action = f"control{k}"
            reuse = next((a for a in spec.get("reuse", []) if a in original and original[a]["button"] == key), None)
            if reuse:
                actions[action] = original[reuse]
                event = "on_tap"
            else:
                if key not in BUTTONS:
                    raise ValueError(key)
                actions[action] = dict(kind="button", button=key, frames=4)
                event = "on_press"
            if key in spec.get("show", {}):
                actions[action]["show_page"] = spec["show"][key]
            text([36 + k*(width+24), 905, width, 140], label, 5,
                 "#101723" if k == 0 else "#ffffff", bg=accent if k == 0 else "#303f59",
                 pill=True, **{event: action})
        pages.append(dict(id=name, widgets=widgets))
    return dict(canvas_w=1240, canvas_h=1080, background="#101723", actions=actions, pages=pages)


def build(title, out, source=None):
    if not re.fullmatch("[0-9A-F]{16}", title):
        raise ValueError("Expected a title ID")
    profile = GAMES / title
    spec = json.loads((profile / "panel.json").read_text())
    if source and not (spec.get("fields") or spec.get("reuse")):
        raise ValueError("No source bindings for this edition. Omit --source to build the standalone panel.")
    original = read_source(source, spec.get("source")) if source else None
    base = dict(format=1, title_id=title, name=spec["name"], version="1.0.0")
    manifest = dict(base, **panel(spec, original))
    with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED) as z:
        z.writestr("package.json", json.dumps(dict(base, type="dual-screen-mod")))
        z.writestr("dualscreen/manifest.json", json.dumps(manifest))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("title", help="Target title ID")
    parser.add_argument("--source", type=Path, help="Optional companion from the related edition")
    parser.add_argument("--out", type=Path, help="Destination .dsmod.zip")
    args = parser.parse_args()
    out = args.out or Path(args.title + ".dsmod.zip")
    try:
        if out.exists():
            raise ValueError(f"Destination already exists: {out}")
        build(args.title, out, args.source)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, zipfile.BadZipFile) as e:
        parser.error(str(e))
    print(out)


if __name__ == "__main__":
    main()
