"""巡检 01-Inbox 笔记：议论文/公开信 的 EN、FR 两版字数是否落在 480–520，英文里是否混入法语。

用法：python -u verify_notes.py [glob]    （默认 01-Inbox/*.md）
"""
import re
import sys
from pathlib import Path

LEN_LO, LEN_HI = 480, 520
WORD_RE = re.compile(r"[A-Za-zÀ-ÿ'’-]+")
FR_WORDS = re.compile(
    r"\b(des|les|une|vous|nous|sont|pour|dans|avec|mais|être|cette|aux|leur|ses"
    r"|comme|tout|pas|sur|par|au|du|est|qui|que|votre|notre|ainsi|donc)\b", re.I)

SEC_ESSAY = "范文 · 议论文"
SEC_LETTER = "范文 · 公开信"


def wc(t):
    return len(WORD_RE.findall(t or ""))


def split_sections(md):
    """按 `## ` 标题切段，返回 {标题关键词: 正文}。"""
    out, cur, buf = {}, None, []
    for line in md.splitlines():
        if line.startswith("## "):
            if cur is not None:
                out[cur] = "\n".join(buf)
            cur, buf = line[3:].strip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf)
    return out


def pair(section_md):
    """取该段里 精讲之前 的英文块与法文块（兼容英在前或法在前）。"""
    body = section_md.split("### ")[0]
    m = re.search(r"\*\*English\*\*\s*(.*?)\s*\*\*Français\*\*\s*(.*)", body, re.S)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    m = re.search(r"\*\*Français\*\*\s*(.*?)\s*\*\*English\*\*\s*(.*)", body, re.S)
    if m:
        return m.group(2).strip(), m.group(1).strip()
    return "", ""


def status(t):
    if not t:
        return "MISSING"
    n = wc(t)
    if n < LEN_LO:
        return f"SHORT {n}(-{LEN_LO - n})"
    if n > LEN_HI:
        return f"LONG {n}(+{n - LEN_HI})"
    return f"OK {n}"


def main():
    pat = sys.argv[1] if len(sys.argv) > 1 else "01-Inbox/*.md"
    files = sorted(Path(".").glob(pat))
    bad = 0
    for f in files:
        md = f.read_text(encoding="utf-8")
        secs = split_sections(md)
        essay = next((v for k, v in secs.items() if SEC_ESSAY in k), "")
        letter = next((v for k, v in secs.items() if SEC_LETTER in k), "")
        rows, file_bad = [], False
        for name, sec in (("ESSAY ", essay), ("LETTER", letter)):
            en, fr = pair(sec)
            bleed = len(FR_WORDS.findall(en)) if en else 0
            flag = f"  BLEEDx{bleed}" if bleed >= 2 else ""
            rows.append(f"{name} EN[{status(en)}]{flag} FR[{status(fr)}]")
            if bleed >= 2 or wc(en) not in range(LEN_LO, LEN_HI + 1) \
               or wc(fr) not in range(LEN_LO, LEN_HI + 1):
                bad += 1
                file_bad = True
        mark = ">>" if file_bad else "  "
        print(f"{mark} {f.name}\n     " + "\n     ".join(rows))
    print(f"\n{len(files)} notes, {bad} problems.")


if __name__ == "__main__":
    main()
