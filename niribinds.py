#!/usr/bin/env python3
"""
niri-binds.py — parse niri's config.kdl keybinds and browse them in a
searchable terminal UI.

Usage:
    ./niri-binds.py                      # reads ~/.config/niri/config.kdl
    ./niri-binds.py /path/to/config.kdl  # explicit path

Controls:
    type       filter (matches key combo, action, or description)
    Up/Down    move selection
    Tab        toggle the list between hotkey titles and raw commands
    Esc/Ctrl-C quit
    Enter      run the selected bind's action via `niri msg action ...`
               and quit

Requires the `niri` CLI to be on PATH (it ships with niri itself).
"""

import curses
import os
import re
import shlex
import subprocess
import sys

DEFAULT_CONFIG = os.path.expanduser("~/.config/niri/config.kdl")


def find_binds_block(text: str) -> str:
    """Return the raw contents of the top-level `binds { ... }` block."""
    m = re.search(r"\bbinds\s*\{", text)
    if not m:
        raise ValueError("no `binds { ... }` block found in config")
    start = m.end()
    depth = 1
    i = start
    while i < len(text) and depth > 0:
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
        i += 1
    return text[start : i - 1]


def strip_comments(line: str) -> tuple[str, str]:
    """Split a line into (code, comment) on an unquoted `//`."""
    in_quotes = False
    i = 0
    while i < len(line) - 1:
        c = line[i]
        if c == '"':
            in_quotes = not in_quotes
        elif not in_quotes and line[i] == "/" and line[i + 1] == "/":
            return line[:i], line[i + 2 :].strip()
        i += 1
    return line, ""


def split_entries(block: str):
    """Yield individual bind statements (key combo + its `{ ... }` body)."""
    i = 0
    n = len(block)
    while i < n:
        # find start of next non-whitespace token
        while i < n and block[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        if block[i : i + 2] == "//":
            # whole-line comment, skip to end of line but remember it
            j = block.find("\n", i)
            if j == -1:
                j = n
            yield ("COMMENT", block[i + 2 : j].strip())
            i = j
            continue
        # collect until we hit the matching closing brace of this entry
        start = i
        depth = 0
        seen_open = False
        while i < n:
            if block[i] == "{":
                depth += 1
                seen_open = True
            elif block[i] == "}":
                depth -= 1
                if seen_open and depth == 0:
                    i += 1
                    break
            elif block[i] == "\n" and not seen_open:
                # a line with no braces at all (rare) — treat newline as end
                break
            i += 1
        yield ("ENTRY", block[start:i])


def parse_entry(raw: str):
    code, inline_comment = strip_comments(raw)
    m = re.match(r"\s*([^\s{]+)\s*([^{]*)\{(.*)\}\s*$", code, re.DOTALL)
    if not m:
        return None
    key_combo, props, action = m.groups()
    action = " ".join(action.split())
    props = props.strip()

    title = ""
    tm = re.search(r'hotkey-overlay-title\s*=\s*"([^"]*)"', props)
    if tm:
        title = tm.group(1)

    desc = title or inline_comment
    return {
        "key": key_combo.strip(),
        "action": action.rstrip(";").strip(),
        "props": props,
        "desc": desc,
    }


BOX_CHARS = set("─│╭╮╰╯┌┐└┘├┤┬┴┼═║╔╗╚╝╠╣╦╩╬━┃┏┓┗┛┣┫┳┻╋")


def meaningful_comment(text: str) -> str:
    """Strip box-drawing decoration; return '' if nothing but border art is left."""
    stripped = "".join(ch for ch in text if ch not in BOX_CHARS).strip()
    return stripped if any(ch.isalnum() for ch in stripped) else ""


def load_binds(path: str):
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    block = find_binds_block(text)

    binds = []
    pending_comment = ""
    for kind, val in split_entries(block):
        if kind == "COMMENT":
            pending_comment = meaningful_comment(val)
            continue
        entry = parse_entry(val)
        if entry is None:
            pending_comment = ""
            continue
        if not entry["desc"]:
            entry["desc"] = pending_comment
        pending_comment = ""
        binds.append(entry)
    return binds


def matches(entry, needle: str) -> bool:
    if not needle:
        return True
    needle = needle.lower()
    haystack = f"{entry['key']} {entry['action']} {entry['desc']}".lower()
    return all(tok in haystack for tok in needle.split())


def highlight_mask(text: str, tokens):
    """Boolean mask over `text`, True where it overlaps a search token (case-insensitive)."""
    mask = [False] * len(text)
    low = text.lower()
    for tok in tokens:
        if not tok:
            continue
        start = 0
        while True:
            idx = low.find(tok, start)
            if idx == -1:
                break
            for i in range(idx, min(idx + len(tok), len(mask))):
                mask[i] = True
            start = idx + 1  # allow overlapping matches
    return mask


def draw_matched(win, y, x, text, width, base_attr, hl_attr, tokens):
    """Draw `text` truncated/padded to `width`, highlighting substrings matching `tokens`."""
    mask = highlight_mask(text, tokens) if tokens else []
    n = min(len(text), width)
    i = 0
    cx = x
    while i < n:
        cur = mask[i] if i < len(mask) else False
        j = i
        while j < n and (mask[j] if j < len(mask) else False) == cur:
            j += 1
        try:
            win.addnstr(y, cx, text[i:j], j - i, hl_attr if cur else base_attr)
        except curses.error:
            pass
        cx += j - i
        i = j
    if n < width:
        try:
            win.addnstr(y, cx, " " * (width - n), width - n, base_attr)
        except curses.error:
            pass


NAMED_ARG_RE = re.compile(r"^([A-Za-z][A-Za-z0-9-]*)=(.*)$")


def build_niri_cmd(action: str) -> list:
    """Turn a bind's action text into a `niri msg action ...` argv list.

    `niri msg action` is a clap CLI: bare positional values (a spawn target,
    a width like "-10%", a workspace index) must come after a `--`
    separator or clap will misparse/reject them — this bit me with
    `set-column-width "-10%"`, where "-10%" looks like a flag. Named
    args written as `key=value` inside the KDL action body become
    `--key value` flags instead.
    """
    tokens = shlex.split(action)
    if not tokens:
        raise ValueError("empty action")
    name, rest = tokens[0], tokens[1:]

    named, positional = [], []
    for t in rest:
        m = NAMED_ARG_RE.match(t)
        if m:
            named += [f"--{m.group(1)}", m.group(2)]
        else:
            positional.append(t)

    cmd = ["niri", "msg", "action", name] + named
    if positional:
        cmd += ["--"] + positional
    return cmd


def run_tui(stdscr, binds):
    curses.curs_set(0)
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_CYAN, -1)      # prompt accent
    curses.init_pair(2, curses.COLOR_YELLOW, -1)     # key combos
    curses.init_pair(3, curses.COLOR_CYAN, -1)       # header / selection bar (paired w/ reverse)
    curses.init_pair(4, -1, -1)                      # border — terminal's own default fg/bg
    curses.init_pair(5, curses.COLOR_RED, -1)        # no-matches / errors
    curses.init_pair(6, curses.COLOR_GREEN, -1)      # matched search text

    PROMPT_ATTR = curses.color_pair(1) | curses.A_BOLD
    BAR_ATTR = curses.color_pair(3) | curses.A_REVERSE | curses.A_BOLD
    KEY_ATTR = curses.color_pair(2) | curses.A_BOLD
    LABEL_ATTR = curses.A_NORMAL
    HL_ATTR = curses.color_pair(6) | curses.A_BOLD

    query = ""
    selected = 0
    show_action = False  # Tab toggles between hotkey titles and raw commands

    def run_selected(entry):
        try:
            cmd = build_niri_cmd(entry["action"])
        except ValueError:
            return
        try:
            subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

    while True:
        stdscr.erase()
        h, w = stdscr.getmaxyx()

        if h < 8 or w < 30:
            stdscr.addnstr(0, 0, "window too small", w)
            stdscr.refresh()
            ch = stdscr.getch()
            if ch == 27:
                break
            continue

        border_attr = curses.color_pair(4)
        stdscr.attron(border_attr)
        stdscr.border()
        stdscr.attroff(border_attr)

        inner_w = w - 2  # usable width between the side borders

        filtered = [b for b in binds if matches(b, query)]
        selected = max(0, min(selected, len(filtered) - 1)) if filtered else 0

        key_col = max((len(b["key"]) for b in binds), default=10)
        key_col = min(key_col, max(12, inner_w // 4))
        vline_x = 1 + key_col + 2  # column where the keymap/title divider sits

        mode = "commands" if show_action else "titles"
        header = f" niri binds  ({len(filtered)}/{len(binds)})  —  Esc quit · Enter run · Tab: {mode} "
        stdscr.addnstr(1, 1, header.ljust(inner_w), inner_w, BAR_ATTR)

        prompt = f" / {query}"
        stdscr.addnstr(2, 1, prompt.ljust(inner_w), inner_w, PROMPT_ATTR)

        stdscr.attron(border_attr)
        stdscr.hline(3, 1, curses.ACS_HLINE, inner_w)
        stdscr.addch(3, 0, curses.ACS_LTEE)
        stdscr.addch(3, w - 1, curses.ACS_RTEE)
        if 1 <= vline_x <= w - 2:
            stdscr.addch(3, vline_x, curses.ACS_TTEE)
        stdscr.attroff(border_attr)

        list_top = 4
        visible_rows = (h - 1) - list_top
        start = max(0, selected - visible_rows + 1) if selected >= visible_rows else 0
        tokens = query.lower().split()

        for row, b in enumerate(filtered[start : start + visible_rows]):
            y = list_top + row
            is_sel = (start + row) == selected
            row_attr = BAR_ATTR if is_sel else LABEL_ATTR
            key_attr = BAR_ATTR if is_sel else KEY_ATTR
            key_str = b["key"].ljust(key_col)
            left = f" {key_str} "
            draw_matched(stdscr, y, 1, left, len(left), key_attr, HL_ATTR, tokens)
            if 1 <= vline_x <= w - 2:
                stdscr.addch(y, vline_x, curses.ACS_VLINE, row_attr if is_sel else border_attr)
            label = b["action"] if show_action else (b["desc"] if b["desc"] else b["action"])
            right_x = vline_x + 1
            right_w = max(0, (w - 1) - right_x)
            draw_matched(stdscr, y, right_x, " " + label, right_w, row_attr, HL_ATTR, tokens)

        if not filtered:
            stdscr.addnstr(list_top, 1, " no matches", inner_w, curses.color_pair(5) | curses.A_DIM)

        if 1 <= vline_x <= w - 2:
            stdscr.attron(border_attr)
            stdscr.addch(h - 1, vline_x, curses.ACS_BTEE)
            stdscr.attroff(border_attr)

        stdscr.refresh()
        ch = stdscr.getch()

        if ch in (27,):  # Esc
            break
        elif ch in (curses.KEY_ENTER, 10, 13):
            if filtered:
                run_selected(filtered[selected])
            break
        elif ch == curses.KEY_UP:
            selected -= 1
        elif ch == curses.KEY_DOWN:
            selected += 1
        elif ch in (curses.KEY_BACKSPACE, 127, 8):
            query = query[:-1]
            selected = 0
        elif ch == 9:  # Tab
            show_action = not show_action
        elif ch == curses.KEY_RESIZE:
            pass
        elif 32 <= ch < 127:
            query += chr(ch)
            selected = 0


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CONFIG
    if not os.path.isfile(path):
        print(f"error: config not found at {path}", file=sys.stderr)
        sys.exit(1)

    try:
        binds = load_binds(path)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)

    if not binds:
        print("error: no keybinds parsed — check the config format", file=sys.stderr)
        sys.exit(1)

    curses.wrapper(run_tui, binds)


if __name__ == "__main__":
    main()
