"""Add the thumb-chord test layer to a Chrysalis layout export.

Writes layer 6 (empty): every right-half key sends a plain key of its own,
so the computer sees every press, thumbs and palm included. Letters keep
their layer-0 codes; keys that send nothing plain on layer 0 get letters
that layer 0 doesn't use (F13-F24 trigger things in the user's desktop).
Thumbs, by matrix position (physically inner edge -> outward):
(0,8) Space, (1,8) `q` instead of OSL#1, (2,8) Right Shift instead of the
one-shot, (3,8) Right Ctrl instead of the one-shot (Ctrl-C quits the
test); palm (3,9) `j`.
`measure/chord.py` works out layers 1, 2 and 5 in software.

Entry and exit: the left `5` key (matrix 0,5) is LockTo #6 on layers 0 and
6 (LockTo toggles its layer, like the two-hand toggle LockTo #3).

Usage: python3 measure/make_chord_layer.py IN.json OUT.json
"""
import json
import sys

from model100 import MATRIX

LAYER = 6
LOCKTO = 17408
ENTRY = (0, 5)            # left half, number row, the `5` key
LAYER_KEY = (1, 8)
THUMBS = {(0, 8): (44, "Space"), LAYER_KEY: (20, "q"), (2, 8): (229, "Shift"),
          (3, 8): (228, "Ctrl"), MATRIX["palm"]: (13, "j")}
LETTER = {4 + i: chr(97 + i) for i in range(26)}
SPARES = [14, 26, 27, 28, 5, 9, 24]   # k w x y b f u: not on layer 0


def key(code, label, **extra):
    return {"code": code, "label": label, **extra}


def lockto(n):
    return key(LOCKTO + n, {"hint": "LockTo", "base": f"#{n}"}, target=n,
               rangeStart=LOCKTO, categories=["layer", "locktolayer"])


def build(d):
    km = d["keymaps"]
    if any(k["code"] != 65535 for k in km[LAYER]):
        sys.exit(f"layer {LAYER} is not empty, refusing to overwrite")
    r, c = ENTRY
    if km[0][r * 16 + c]["code"] not in (65535, 0):
        sys.exit(f"layer 0 {ENTRY} is in use, refusing to overwrite")
    used = {code for code, _ in THUMBS.values()}
    spares = iter(SPARES)
    for pos, (r, c) in MATRIX.items():
        if (r, c) in THUMBS:
            code, lab = THUMBS[(r, c)]
        else:
            code, lab = km[0][r * 16 + c]["code"], None
            if not 0 < code < 256 or code in used:
                code = next(spares)
                lab = None
        used.add(code)
        km[LAYER][r * 16 + c] = key(code, {"base": lab or LETTER.get(code) or km[0][r * 16 + c]["label"]["base"]})
    r, c = ENTRY
    km[0][r * 16 + c] = lockto(LAYER)
    km[LAYER][r * 16 + c] = lockto(LAYER)
    cfg = d.get("deviceConfiguration", {})
    if "keymap.custom" in cfg:
        if len(cfg["keymap.custom"].split()) != sum(len(l) for l in km):
            sys.exit("keymap.custom length mismatch, refusing to guess")
        cfg["keymap.custom"] = " ".join(str(k["code"]) for l in km for k in l)
    names = cfg.get("layernames", {}).get("names")
    if names and not names[LAYER]:
        names[LAYER] = "chord"
    return d


def main(src, dst):
    d = build(json.load(open(src)))
    json.dump(d, open(dst, "w"), indent=2, ensure_ascii=False)
    print(f"wrote {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
