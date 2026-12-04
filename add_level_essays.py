# -*- coding: utf-8 -*-
"""给魁省话题笔记补 11 岁 / Sec 3 两个简化版议论文范文。

C1 范文继续留给 Sec 5 / 成人；本脚本只处理 01-Inbox/*_quebec_*.md，
把两版简化范文插在 C1 议论文之前，并用标记包起来，方便重复运行替换。

用法：
    python add_level_essays.py           # 已存在标记的笔记跳过
    python add_level_essays.py --force   # 重新生成并覆盖
    python add_level_essays.py --fix-short  # 只把字数不足的版本扩写到达标
"""
import argparse
import re
import sys
from pathlib import Path

from convert import chat

BASE = Path(__file__).resolve().parent
INBOX = BASE / "01-Inbox"

START = "<!-- LEVEL_ESSAYS_START -->"
END = "<!-- LEVEL_ESSAYS_END -->"
ANCHOR = "## ✍️ 范文 · 议论文 Model Essay (C1)"

ELEVE_SYSTEM = """你是魁北克小学五年级（约 11 岁）的法语写作老师。请根据辩题和正反立场，写一段 80–120 词的法语短文。

结构：表明观点 + 两个理由 + 一个例子。用 A1–A2 词汇和现在时，连接词用 d'abord / ensuite / par exemple / donc；不要用虚拟式，不要长难句。

硬性规则：不得出现任何数字、百分比、研究或调查引用，也不要写 "de plus en plus" 这类趋势断言；不要编造具体事实。

只输出下面三段，不要解释：
<<<FR>>>
法语短文
<<<EN>>>
英文翻译
<<<TIP>>>
- 中文写作提示
- 中文写作提示
- 中文写作提示"""

SEC3_SYSTEM = """你是魁北克中学三年级（约 14 岁）的法语写作老师。请根据辩题和正反立场，写一篇 250–300 词的法语议论文。

结构四段：引言（用一个常见现象引出问题，并亮明立场）；两个主体段（每段一个论点 + 一个具体但日常的例子）；结论（先让步，再重申立场）。用 B1 水平，句子清楚，连接词用 d'abord / ensuite / certes… mais / en conclusion。

硬性规则：不得出现任何数字、百分比、研究或调查引用，也不要写 "de plus en plus" 这类趋势断言；不要编造具体事实。

只输出下面三段，不要解释：
<<<FR>>>
法语短文
<<<EN>>>
英文翻译
<<<TIP>>>
- 中文写作提示
- 中文写作提示
- 中文写作提示"""


def fr_words(text):
    return re.findall(r"[A-Za-zÀ-ÿ'’-]+", text)


def parse_output(raw):
    m = re.search(r"<<<FR>>>\s*(.*?)\s*<<<EN>>>\s*(.*?)\s*<<<TIP>>>\s*(.*)", raw, re.S)
    if not m:
        return None
    fr, en, tip = (x.strip() for x in m.groups())
    fr = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", fr).strip()
    en = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", en).strip()
    return fr, en, tip


def check(fr, level):
    """返回问题描述；没问题返回空字符串。"""
    n = len(fr_words(fr))
    lo, hi = (80, 120) if level == "eleve" else (250, 300)
    if not (lo <= n <= hi):
        return f"法语字数 {n}，要求 {lo}–{hi} 词"
    if re.search(r"\d", fr):
        return "出现了数字"
    for bad in ("une étude", "des études", "les recherches", "un sondage", "les statistiques", "de plus en plus"):
        if bad in fr.lower():
            return f"出现了不可核实的表述：{bad}"
    return ""


def generate(title, context, level):
    system = ELEVE_SYSTEM if level == "eleve" else SEC3_SYSTEM
    user = f"辩题：{title}\n\n可参考的三语导读：\n{context}"
    last = None
    for attempt in range(3):
        raw = chat(system, user, max_tokens=2000 if level == "eleve" else 3000, temperature=0.3)
        parsed = parse_output(raw)
        if not parsed:
            user = "上次输出缺少 <<<FR>>> / <<<EN>>> / <<<TIP>>> 标记，请严格按格式重写。\n\n" + user
            continue
        fr, en, tip = parsed
        problem = check(fr, level)
        if not problem:
            return fr, en, tip
        last = (fr, en, tip)
        user = f"上次的问题：{problem}。请重写，严格遵守字数与禁用项。\n\n" + user
    if last:
        print(f"  [告警] {level} 重试 3 次仍有问题，保留最后一次结果")
        return last
    raise RuntimeError(f"{title} / {level} 生成失败")


def render(level, fr, en, tip):
    label = "A1–A2 · 11 岁" if level == "eleve" else "B1 · Sec 3"
    return f"""## ✍️ 范文 · 议论文 Model Essay ({label})

**Français**

{fr}

**English**

{en}

### 写作提示（中文）

{tip}"""


EXPAND_SYSTEM = {
    "eleve": """下面是一篇魁北克五年级（约 11 岁）的 A1–A2 法语短文，但字数不足。请在保留原观点、两个理由、一个例子的前提下，扩写到 90–110 词。

仍然只用简单词汇和现在时，不要虚拟式或长难句；不得出现数字、百分比、研究或调查引用，也不要写 "de plus en plus" 这类趋势断言。

只输出：
<<<FR>>>
扩写后的法语短文
<<<EN>>>
英文翻译""",
    "sec3": """下面是一篇魁北克中学三年级（约 14 岁）的 B1 法语议论文，但字数不足。请在保留四段结构（引言、两个主体段、结论含让步）的前提下，扩写到 260–290 词。

不得出现数字、百分比、研究或调查引用，也不要写 "de plus en plus" 这类趋势断言。

只输出：
<<<FR>>>
扩写后的法语短文
<<<EN>>>
英文翻译""",
}


def parse_two(raw):
    m = re.search(r"<<<FR>>>\s*(.*?)\s*<<<EN>>>\s*(.*)", raw, re.S)
    if not m:
        return None
    fr, en = (re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", x).strip() for x in m.groups())
    return fr, en


def expand(fr, en, level):
    last = (fr, en)
    user = f"当前法语短文（{len(fr_words(fr))} 词）：\n{fr}\n\n英文对照：\n{en}"
    for _ in range(3):
        raw = chat(EXPAND_SYSTEM[level], user, max_tokens=3000, temperature=0.3)
        parsed = parse_two(raw)
        if not parsed:
            continue
        last = parsed
        problem = check(parsed[0], level)
        if not problem:
            return parsed
        user = f"上次的问题：{problem}。请调整字数后重写。\n\n{user}"
    return last


def section_re(level):
    label = "A1–A2 · 11 岁" if level == "eleve" else "B1 · Sec 3"
    return re.compile(
        r"(## ✍️ 范文 · 议论文 Model Essay \(" + re.escape(label) + r"\)\n)(.*?)(?=\n## ✍️|\Z)",
        re.S,
    )


def section_parts(body):
    fr = re.search(r"\*\*Français\*\*\s*(.*?)\n\s*\*\*English\*\*", body, re.S)
    en = re.search(r"\*\*English\*\*\s*(.*?)\n\s*### 写作提示", body, re.S)
    tip = re.search(r"### 写作提示（中文）\s*(.*)", body, re.S)
    if not (fr and en and tip):
        return None
    return fr.group(1).strip(), en.group(1).strip(), tip.group(1).strip()


def fix_short(files):
    for path in files:
        text = path.read_text(encoding="utf-8")
        m = re.search(re.escape(START) + r".*?" + re.escape(END), text, re.S)
        if not m:
            print(f"[跳过] {path.name}（还没有简化版）")
            continue
        block = m.group(0)
        changed = False
        for level, minimum in (("eleve", 80), ("sec3", 250)):
            sm = section_re(level).search(block)
            if not sm:
                continue
            parts = section_parts(sm.group(2))
            if not parts:
                continue
            fr, en, tip = parts
            if len(fr_words(fr)) >= minimum:
                continue
            print(f"[扩写] {path.name} / {level}（{len(fr_words(fr))} 词）")
            fr, en = expand(fr, en, level)
            body = f"**Français**\n\n{fr}\n\n**English**\n\n{en}\n\n### 写作提示（中文）\n\n{tip}"
            block = block[:sm.start(2)] + body + block[sm.end(2):]
            changed = True
        if changed:
            text = text[:m.start()] + block + text[m.end():]
            path.write_text(text, encoding="utf-8")
            print(f"  已更新 {path.name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="已有标记也重新生成")
    ap.add_argument("--fix-short", action="store_true", help="只扩写现有简化版中字数不足的")
    args = ap.parse_args()

    files = sorted(INBOX.glob("*_quebec_*.md"))
    if not files:
        print("没有找到 01-Inbox/*_quebec_*.md")
        return

    if args.fix_short:
        fix_short(files)
        return

    for path in files:
        text = path.read_text(encoding="utf-8")
        if START in text and not args.force:
            print(f"[跳过] {path.name}（已有简化版）")
            continue

        m = re.search(r"^#\s+(.+)$", text, re.M)
        title = m.group(1).strip() if m else path.stem
        s = text.find("## 🎯 三语导读")
        e = text.find("## 📖 背景")
        context = text[s:e if e != -1 else s + 1800][:1800] if s != -1 else text[:1800]

        print(f"[生成] {title}")
        eleve = generate(title, context, "eleve")
        sec3 = generate(title, context, "sec3")

        block = (
            f"{START}\n\n"
            f"{render('eleve', *eleve)}\n\n"
            f"{render('sec3', *sec3)}\n\n"
            f"{END}"
        )

        if START in text:
            text = re.sub(re.escape(START) + r".*?" + re.escape(END), block, text, flags=re.S)
        elif ANCHOR in text:
            text = text.replace(ANCHOR, block + "\n\n" + ANCHOR, 1)
        else:
            text = text.rstrip() + "\n\n" + block + "\n"

        path.write_text(text, encoding="utf-8")
        print(f"  已写入 {path.name}")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    main()
