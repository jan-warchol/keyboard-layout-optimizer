#!/usr/bin/env python3
"""Thumb chords: how far apart do "simultaneous" presses land, and how soon
after one thumb key does the other come when they are meant in sequence?

The answer sets the window of a firmware chord (Kaleidoscope Chord plugin):
longer than the skew of intended chords, shorter than the gap of
intended sequences.

Runs on the chord test layer (layer 6, `make_chord_layer.py`; the left `5`
key switches to it and back). There the right thumbs send Space, `q` (the
layer key, OSL#1 on layer 0), Shift and Ctrl, the palm `j`: plain keys,
so the computer sees every press. Layers 1, 2 (Polish) and 5 (palm) are
worked out here from keymap/model100.json.

  python3 measure/chord.py drill [--reps 8] [--rounds 3]
      press a pair together, then the letter shown. Pairs:
        inner  Space + layer key   (the Polish chord)
        middle layer key + Shift
        palm   layer key + palm
      in blocks: one pair and one letter, `reps` times in a row (Enter
      starts a block); the pairs in this order, `rounds` times, letters
      a, e, s by round. A press with other thumb keys, a missing one or
      a wrong letter is shown and not counted: the same press again.
  python3 measure/chord.py type [--text data/chord-test.txt]
      type a Polish text normally on the current layout, Polish letters
      with the two inner thumb keys together. The text is dense in
      " w", " u", capital layer-1 letters and Polish letters after Space:
      the sequences a chord window could swallow. Space + layer key before
      a letter is read as the chord or as Space + layer-1 letter, whichever
      matches the text.
  python3 measure/chord.py seq [--reps 8] [--rounds 2]
      short phrases typed over and over, one phrase per block (Enter
      starts it): "i w" (Space, then layer key), "się" (chord after a
      letter), "że" (Space, then the chord), "Wiem." (Shift + layer key),
      "Źle." (Shift + chord). Easier than the text while the layout is
      new; the text shows real flow.
  python3 measure/chord.py report
      chord skew and sequence gaps per pair, and the window between them.

Data: data/measurements/chord.jsonl, one JSON per run, raw key events
included ([linux code, 1 down / 0 up, t ms]).
"""
import argparse
import datetime
import json
import os
import select
import sys
import termios
import tty

from measure import DATA, EV_KEY, EVENT, Keyboard, screen, strip_escapes, text_view
from model100 import MATRIX

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
KEYMAP = os.path.join(ROOT, "keymap", "model100.json")
OUT = os.path.join(DATA, "chord.jsonl")
TEXT_DEFAULT = os.path.join(ROOT, "data", "chord-test.txt")
TEST_LAYER = 6

# HID usage -> Linux evdev code (keys used on the right half)
HID_TO_LINUX = {**{4 + i: c for i, c in enumerate(
    [30, 48, 46, 32, 18, 33, 34, 35, 23, 36, 37, 38, 50, 49, 24, 25, 16, 19, 31, 20, 22, 47, 17, 45, 21, 44])},
    **{30 + i: c for i, c in enumerate([2, 3, 4, 5, 6, 7, 8, 9, 10, 11])},
    40: 28, 41: 1, 42: 14, 43: 15, 44: 57, 45: 12, 46: 13, 47: 26, 48: 27, 49: 43, 51: 39,
    52: 40, 53: 41, 54: 51, 55: 52, 56: 53, 76: 111, 224: 29, 225: 42, 226: 56, 227: 125,
    228: 97, 229: 54, 230: 100, 231: 126,
    **{104 + i: c for i, c in enumerate([183, 184, 185, 186, 187, 188, 189, 190, 191, 192, 193, 194])}}

# HID usage -> character (US layout; Polish programmer's for AltGr)
BASE = {**{4 + i: chr(97 + i) for i in range(26)}, **{30 + i: "1234567890"[i] for i in range(10)},
        40: "\n", 44: " ", 45: "-", 46: "=", 47: "[", 48: "]", 49: "\\", 51: ";", 52: "'",
        53: "`", 54: ",", 55: ".", 56: "/"}
SHIFTED = {**{4 + i: chr(65 + i) for i in range(26)}, **{30 + i: "!@#$%^&*()"[i] for i in range(10)},
           40: "\n", 44: " ", 45: "_", 46: "+", 47: "{", 48: "}", 49: "|", 51: ":", 52: '"',
           53: "~", 54: "<", 55: ">", 56: "?"}
ALTGR = dict(zip("acelnosxz", "ąćęłńóśźż"))

# physical thumb keys by matrix position, inner edge outward
THUMB_NAMES = {(0, 8): "space", (1, 8): "layer", (2, 8): "shift", (3, 8): "ctrl", MATRIX["palm"]: "palm"}
PAIRS = {"inner": ("space", "layer"), "middle": ("layer", "shift"), "palm": ("layer", "palm")}
ROUND_LETTERS = "aes"   # ą ę ś on the Polish layer: realistic for the inner pair


def code_char(code, shift):
    """Character a keymap code types (None for non-character keys)."""
    if code >= 0x2000 or code in (0, 65535):
        return None
    hid, flags = code & 0xFF, code >> 8
    shift = shift or bool(flags & 8)
    if flags & 4:                                   # AltGr
        ch = ALTGR.get(BASE.get(hid))
        return ch and (ch.upper() if shift else ch)
    return (SHIFTED if shift else BASE).get(hid)


class Layout:
    def __init__(self, path=KEYMAP):
        self.km = [[k["code"] for k in layer] for layer in json.load(open(path))["keymaps"]]
        import make_chord_layer
        test, (r, c) = self.km[TEST_LAYER], make_chord_layer.LAYER_KEY
        if test[r * 16 + c] != make_chord_layer.THUMBS[(r, c)][0]:
            print(f"warning: {os.path.relpath(path)} has no chord test layer on layer {TEST_LAYER};"
                  " reading the keyboard's codes from make_chord_layer.py instead", file=sys.stderr)
            d = make_chord_layer.build(json.load(open(path)))
            self.km = [[k["code"] for k in layer] for layer in d["keymaps"]]
        self.pos = {}                               # linux code -> (row, col)
        for i, code in enumerate(self.km[TEST_LAYER]):
            if code in HID_TO_LINUX:
                self.pos[HID_TO_LINUX[code]] = divmod(i, 16)

    def char(self, rc, layers, shift):
        """Character at matrix position rc with layers active (top first);
        transparent keys fall through to lower layers, then layer 0."""
        r, c = rc
        for layer in list(layers) + [0]:
            code = self.km[layer][r * 16 + c]
            if code != 65535:
                return code_char(code, shift)
        return None


def thumb(rc):
    return THUMB_NAMES.get(rc)


def read_keys(kb, fds, timeout=None):
    """Kernel key events (code, down, t) of the keyboard, while focused;
    'quit' on Ctrl-C in the terminal."""
    r, _, _ = select.select(fds, [], [], timeout)
    for f in r:
        if f == sys.stdin.fileno():
            raw = os.read(f, 1024)
            i, o = raw.rfind(b"\x1b[I"), raw.rfind(b"\x1b[O")
            if i != o:
                kb.focused = i > o
            if b"\x03" in strip_escapes(raw):
                yield "quit"
            continue
        try:
            buf = os.read(f, EVENT.size * 64)
        except BlockingIOError:
            continue
        for j in range(0, len(buf) - EVENT.size + 1, EVENT.size):
            sec, usec, typ, code, value = EVENT.unpack_from(buf, j)
            if typ != EV_KEY or value == 2 or not kb.focused:
                continue
            t = sec * 1000 + usec / 1000
            if abs(kb.last.get((code, value), -1e9) - t) < 3:   # same event on two interfaces
                continue
            kb.last[(code, value)] = t
            yield (code, value == 1, t)


class Terminal:
    def __enter__(self):
        self.fd = sys.stdin.fileno()
        self.old = termios.tcgetattr(self.fd)
        tty.setraw(self.fd)
        sys.stdout.write("\x1b[?1004h")
        return self

    def __exit__(self, *exc):
        sys.stdout.write("\x1b[?1004l")
        termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)


def save(rec):
    rec = {"time": datetime.datetime.now().isoformat(timespec="seconds"), **rec}
    with open(OUT, "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- drill

def wait_thumbs_then_key(kb, lay, keys):
    """Thumb presses up to the next other key press: (thumbs, rc, t);
    thumbs = [name, t_down, t_up]."""
    thumbs = []
    while True:
        for ev in read_keys(kb, kb.fds + [sys.stdin.fileno()]):
            if ev == "quit":
                raise KeyboardInterrupt
            keys.append(list(ev))
            code, down, t = ev
            rc = lay.pos.get(code)
            if rc is None:
                continue
            name = thumb(rc)
            if name:
                if down:
                    thumbs.append([name, t, None])
                else:
                    for th in reversed(thumbs):
                        if th[0] == name and th[2] is None:
                            th[2] = t
                            break
            elif down:
                return thumbs, rc, t


def cmd_drill(args):
    """Blocks: one pair with one letter, `reps` times in a row; the pairs in
    a fixed order, `rounds` times, a new letter each round."""
    lay, kb = Layout(), Keyboard()
    blocks = [(pair, ROUND_LETTERS[r % len(ROUND_LETTERS)])
              for r in range(args.rounds) for pair in PAIRS]
    trials, keys, status = [], [], "aborted"
    names = {"space": "Space", "layer": "layer key", "shift": "Shift", "palm": "palm"}
    header = ("Thumb chord drill  ·  press the two keys together, then the letter\n"
              "   (chord test layer: left `5` key)  ·  Ctrl-C quits, saved as aborted")

    def what(pair, letter):
        a, b = PAIRS[pair]
        return f"{names[a]} + {names[b]}, then {letter}"

    def plan(bi):
        lines = []
        for j, (pair, letter) in enumerate(blocks):
            mark = "\x1b[2;32m done \x1b[0m" if j < bi else ("\x1b[1;97;44m now  \x1b[0m" if j == bi else "      ")
            lines.append(f"   {mark} {j + 1:2d}. {what(pair, letter)}")
        return "\n".join(lines)

    with Terminal():
        try:
            for bi, (pair, letter) in enumerate(blocks):
                screen(header, "", plan(bi), "", f"   Next block: \x1b[1m{what(pair, letter)}\x1b[0m,"
                       f" {args.reps} times.  Press Enter to start.")
                while True:
                    _, rc, _ = wait_thumbs_then_key(kb, lay, keys)
                    if lay.km[TEST_LAYER][rc[0] * 16 + rc[1]] == 40:
                        break
                n, msg = 0, ""
                while n < args.reps:
                    dots = " ".join("\x1b[32m●\x1b[0m" if i < n else ("\x1b[1;97;44m○\x1b[0m" if i == n else "○")
                                    for i in range(args.reps))
                    screen(header, "", f"   Block {bi + 1} of {len(blocks)}", "",
                           f"   \x1b[1;97;44m {what(pair, letter)} \x1b[0m", "", f"   {dots}", "", msg)
                    thumbs, rc, t = wait_thumbs_then_key(kb, lay, keys)
                    typed = lay.char(rc, [], False)
                    pressed = [th[0] for th in thumbs]
                    ok = sorted(pressed) == sorted(PAIRS[pair]) and typed == letter
                    trials.append({"pair": pair, "letter": letter, "typed": typed, "t_letter": t,
                                   "thumbs": thumbs, "ok": ok, "block": bi, "index": n})
                    if ok:
                        n, msg = n + 1, ""
                    else:
                        got = " + ".join(names.get(p, p) for p in pressed) or "no thumb key"
                        msg = f"   \x1b[97;41m not counted: {got}, then {typed} \x1b[0m  same again"
            status = "done"
        except KeyboardInterrupt:
            pass
    if trials:
        save({"kind": "drill", "status": status, "reps": args.reps, "trials": trials, "keys": keys})
        print(f"\r\n{status}: {sum(t['ok'] for t in trials)} good trials of {len(trials)}"
              f" -> {os.path.relpath(OUT)}\r")
        report_drill([t for t in trials if t["ok"]])


# ---------------------------------------------------------------- type

def resolve(lay, rc, pending, shift, palm, expect):
    """Text typed by a key press at rc after the thumb presses `pending`.
    Space + layer key read as the chord (Polish layer) or as Space followed
    by layer 1, whichever gives `expect`; without a match, by order."""
    nsp = sum(1 for n, _ in pending if n == "space")
    has_layer = any(n == "layer" for n, _ in pending)
    if palm:
        return " " * nsp + (lay.char(rc, [5], shift) or ""), "palm"
    if has_layer and nsp:
        chord = " " * (nsp - 1) + (lay.char(rc, [2, 1], shift) or "")
        seq = " " * nsp + (lay.char(rc, [1], shift) or "")
        if expect.startswith(chord) and not expect.startswith(seq):
            return chord, "chord"
        if expect.startswith(seq):
            return seq, "seq"
        last_sp = max(t for n, t in pending if n == "space")
        first_layer = min(t for n, t in pending if n == "layer")
        return (chord, "chord") if first_layer < last_sp else (seq, "seq")
    if has_layer:
        return " " * nsp + (lay.char(rc, [1], shift) or ""), "layer"
    return " " * nsp + (lay.char(rc, [], shift) or ""), "plain"


def type_text(kb, lay, target, header, keys):
    """Type `target` (Backspace corrects); returns typed text, one group per
    non-thumb key press (with the thumb presses before it) and Backspaces.
    Ctrl-C raises KeyboardInterrupt; partial results are in the exception's
    `partial` attribute."""
    typed, groups, backspaces = "", [], 0
    pending, held, shift_tap = [], set(), False

    def preview():
        """Spaces pressed since the last letter, shown at once: all of them,
        less the one a Space + layer key chord takes when the text doesn't
        have that many spaces here."""
        nsp = sum(1 for n, _ in pending if n == "space")
        rest = target[len(typed):] if target.startswith(typed) else ""
        lead = len(rest) - len(rest.lstrip(" "))
        if nsp > lead and any(n == "layer" for n, _ in pending):
            nsp -= 1
        return " " * nsp

    def show():
        screen(header, "", text_view(target, typed + preview()), "", f"   backspaces: {backspaces}")
    show()
    try:
        while typed != target:
            for ev in read_keys(kb, kb.fds + [sys.stdin.fileno()]):
                if ev == "quit":
                    raise KeyboardInterrupt
                keys.append(list(ev))
                code, down, t = ev
                rc = lay.pos.get(code)
                if rc is None:
                    continue
                name = thumb(rc)
                if name:
                    (held.add if down else held.discard)(name)
                    if down:
                        pending.append((name, t))
                        shift_tap |= name == "shift"
                        show()
                    continue
                if not down:
                    continue
                hid = lay.km[TEST_LAYER][rc[0] * 16 + rc[1]]
                nsp = sum(1 for n, _ in pending if n == "space")
                if hid == 42:                           # Backspace
                    typed += " " * nsp
                    typed, backspaces = typed[:-1], backspaces + 1
                    text, kind = "\b", "backspace"
                else:
                    expect = target[len(typed):] if target.startswith(typed) else ""
                    text, kind = resolve(lay, rc, pending, shift_tap or "shift" in held,
                                         "palm" in held, expect)
                    typed += text
                groups.append({"t": t, "rc": list(rc), "thumbs": [list(p) for p in pending],
                               "text": text, "kind": kind,
                               "ok": text != "\b" and typed == target[:len(typed)]})
                pending, shift_tap = [], False
                show()
    except KeyboardInterrupt as e:
        e.partial = (typed, groups, backspaces)
        raise
    return typed, groups, backspaces


def cmd_type(args):
    target = open(args.text, encoding="utf-8").read().rstrip("\n")
    lay, kb = Layout(), Keyboard()
    keys, status = [], "aborted"
    header = (f"Chord typing test: {os.path.basename(args.text)}  ·  chord test layer (left `5` key)\n"
              "   type normally, Polish letters with both inner thumb keys; Backspace corrects"
              "  ·  Ctrl-C quits")
    with Terminal():
        try:
            typed, groups, backspaces = type_text(kb, lay, target, header, keys)
            status = "done"
        except KeyboardInterrupt as e:
            typed, groups, backspaces = e.partial if hasattr(e, "partial") else ("", [], 0)
    if groups:
        save({"kind": "type", "status": status, "text": target, "typed": typed,
              "backspaces": backspaces, "groups": groups, "keys": keys})
        print(f"\r\n{status}: {len(typed)} chars, {backspaces} backspaces -> {os.path.relpath(OUT)}\r")
        report_type(groups, "Text typing")


# Short phrases, each typed `reps` times in a row (Space between): the
# moves a chord window could get wrong, without a long text to read.
SEQ_ITEMS = [
    ("i w", "Space, then layer key + w: the gap the window must stay below"),
    ("się", "Polish letter inside a word: chord after a letter"),
    ("że", "Polish letter after Space: Space, then the chord"),
    ("Wiem.", "capital layer-1 letter: Shift and the layer key"),
    ("Źle.", "capital Polish letter: Shift and the chord"),
]


def cmd_seq(args):
    """Blocks: one phrase, `reps` times in a row; all phrases in order,
    `rounds` times."""
    lay, kb = Layout(), Keyboard()
    blocks = [item for _ in range(args.rounds) for item in SEQ_ITEMS]
    keys, done, status = [], [], "aborted"
    header = ("Chord sequence drill  ·  type the phrase over and over, Backspace corrects\n"
              "   (chord test layer: left `5` key)  ·  Ctrl-C quits, finished blocks are saved")

    def plan(bi):
        lines = []
        for j, (phrase, why) in enumerate(blocks):
            mark = "\x1b[2;32m done \x1b[0m" if j < bi else ("\x1b[1;97;44m now  \x1b[0m" if j == bi else "      ")
            lines.append(f"   {mark} {j + 1:2d}. {phrase:<6}  \x1b[2m{why}\x1b[0m")
        return "\n".join(lines)

    with Terminal():
        try:
            for bi, (phrase, why) in enumerate(blocks):
                screen(header, "", plan(bi), "",
                       f"   Next: \x1b[1m{phrase}\x1b[0m, {args.reps} times.  Press Enter to start.")
                while True:
                    _, rc, _ = wait_thumbs_then_key(kb, lay, keys)
                    if lay.km[TEST_LAYER][rc[0] * 16 + rc[1]] == 40:
                        break
                target = " ".join([phrase] * args.reps)
                typed, groups, backspaces = type_text(
                    kb, lay, target, header + f"\n\n   Block {bi + 1} of {len(blocks)}: {why}", keys)
                done.append({"phrase": phrase, "target": target, "typed": typed,
                             "backspaces": backspaces, "groups": groups})
            status = "done"
        except KeyboardInterrupt:
            pass
    if done:
        save({"kind": "seq", "status": status, "reps": args.reps, "blocks": done, "keys": keys})
        print(f"\r\n{status}: {len(done)} blocks -> {os.path.relpath(OUT)}\r")
        report_type([g for b in done for g in b["groups"]], "Sequence drill")


# ---------------------------------------------------------------- report

def pct(v, *ps):
    v = sorted(v)
    return [v[min(len(v) - 1, int(p * len(v)))] for p in ps]


def describe(v):
    if not v:
        return "none"
    v = sorted(v)
    lo, p10, p50, p90, hi = v[0], *pct(v, .1, .5, .9), v[-1]
    return f"n {len(v):3d}  min {lo:4.0f}  p10 {p10:4.0f}  median {p50:4.0f}  p90 {p90:4.0f}  max {hi:4.0f} ms"


def report_drill(trials):
    print("\r\nChord skew (second press after the first), by pair:\r")
    for pair, (a, b) in PAIRS.items():
        ts = [t for t in trials if t["pair"] == pair]
        if not ts:
            continue
        skew, first = [], {a: 0, b: 0}
        for t in ts:
            ta = min(x[1] for x in t["thumbs"] if x[0] == a)
            tb = min(x[1] for x in t["thumbs"] if x[0] == b)
            skew.append(abs(ta - tb))
            first[a if ta < tb else b] += 1
        print(f"  {pair:<6} {describe(skew)}   first: {a} {first[a]}, {b} {first[b]}\r")


def report_type(groups, title):
    """Chords (both inner keys before a Polish letter) by which key came
    first, and sequences: Space then layer key (' w'), Shift and the layer
    key ('W'). Layer key first already works with today's firmware (OSL#1,
    then Space = OSL#2 on layer 1), so the window only has to catch Space
    first."""
    good = [g for g in groups if g["ok"]]
    chord_sp, chord_ly, sp_layer, sh_layer, layer_sh = [], [], [], [], []
    for g in good:
        th = g["thumbs"]
        sp = [t for n, t in th if n == "space"]
        ly = [t for n, t in th if n == "layer"]
        if g["kind"] == "chord":
            s0 = min(sp, key=lambda s: abs(s - ly[0]))     # the chord's Space: nearest the layer key
            (chord_sp if s0 < ly[0] else chord_ly).append(abs(s0 - ly[0]))
            before = [s for s in sp if s < s0]               # word-initial: Space, then the chord
            if before:
                sp_layer.append(min(s0, ly[0]) - max(before))
        elif g["kind"] == "seq" and any(s < ly[0] for s in sp):
            sp_layer.append(ly[0] - max(s for s in sp if s < ly[0]))
        sh = [t for n, t in th if n == "shift"]
        if sh and ly and g["kind"] in ("layer", "seq", "chord"):
            (sh_layer if sh[0] < ly[0] else layer_sh).append(abs(ly[0] - sh[0]))
    print(f"\r\n{title}:\r")
    print(f"  chord, Space first, gap              {describe(chord_sp)}\r")
    print(f"  chord, layer key first, gap          {describe(chord_ly)}\r")
    print(f"  Space -> layer key / chord, sequence {describe(sp_layer)}\r")
    print(f"  Shift -> layer key                   {describe(sh_layer)}\r")
    print(f"  layer key -> Shift                   {describe(layer_sh)}\r")


def cmd_report(args):
    if not os.path.exists(OUT):
        sys.exit(f"no data yet: {os.path.relpath(OUT)}")
    runs = [json.loads(l) for l in open(OUT)]
    report_drill([t for r in runs if r["kind"] == "drill" for t in r["trials"] if t["ok"]])
    report_type([g for r in runs if r["kind"] == "type" for g in r["groups"]], "Text typing")
    report_type([g for r in runs if r["kind"] == "seq" for b in r["blocks"] for g in b["groups"]],
                "Sequence drill")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("drill")
    d.add_argument("--reps", type=int, default=8, help="presses per block")
    d.add_argument("--rounds", type=int, default=3, help="times through the three pairs")
    t = sub.add_parser("type")
    t.add_argument("--text", default=TEXT_DEFAULT)
    q = sub.add_parser("seq")
    q.add_argument("--reps", type=int, default=8, help="phrase repeats per block")
    q.add_argument("--rounds", type=int, default=2, help="times through the phrases")
    sub.add_parser("report")
    args = ap.parse_args()
    {"drill": cmd_drill, "type": cmd_type, "seq": cmd_seq, "report": cmd_report}[args.cmd](args)


if __name__ == "__main__":
    main()
