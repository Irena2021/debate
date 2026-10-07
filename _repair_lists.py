# -*- coding: utf-8 -*-
"""一次性修复：给笔记里「列表项紧跟非空行」处补空行。

LLM 生成精讲时，常把小标题（**好词好句型** / **重点难点**）与其后的
`- 《...》` 列表项直接相连、中间不留空行，Python-Markdown 因此不把
这些行识别成列表，整段挤成一坨。这里用 convert._tidy_list 统一补齐，
再把改动的笔记同步回思源，保证网页与思源排版一致。
"""
import sys
from pathlib import Path

import convert

INBOX = Path(__file__).parent / "01-Inbox"


def note_title(text, stem):
    for line in text.split("\n"):
        if line.startswith("# "):
            return line[2:].strip()
    return stem


def main():
    changed = []
    for p in sorted(INBOX.glob("*.md")):
        text = p.read_text(encoding="utf-8")
        new = convert._tidy_list(text)
        if new != text:
            p.write_text(new, encoding="utf-8")
            changed.append(p)

    print(f"[local] changed {len(changed)} file(s)")
    for p in changed:
        print("  -", p.name)

    ok = 0
    for p in changed:
        text = p.read_text(encoding="utf-8")
        path = f"/{convert.SIYUAN_TREE}/{convert.SIYUAN_INBOX}/{p.stem}"
        try:
            r = convert.siyuan_create(path, note_title(text, p.stem), text)
            if r.get("code") == 0:
                ok += 1
            else:
                print(f"[siyuan] FAIL {p.name}: {r.get('msg')}")
        except Exception as e:
            print(f"[siyuan] ERR {p.name}: {e}")
    print(f"[siyuan] synced {ok}/{len(changed)}")


if __name__ == "__main__":
    sys.exit(main())
