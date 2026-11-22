#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
repair_facts.py — 定点修复笔记范文里「不可核实的事实」表述。

用途：convert.py 生成范文后，若发现数字、研究/调查引述、趋势或规模断言，
只重写相关句子，保留原立场、四段结构与篇幅，并重新生成「范文精讲」。

用法：
    python repair_facts.py                      # 默认修 01-Inbox/*quebec*.md
    python repair_facts.py 01-Inbox/xxx.md ...  # 指定文件
"""
import re
import sys
from pathlib import Path

import convert

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

REPAIR_SYSTEM = """你是魁省议论文校对老师。下面给你同一篇文章的法语版和英语版。请保留原立场、四段结构、段落顺序与大致篇幅（各约 500 词），只改写含「不可核实事实」的句子：

- 删除所有具体数字、百分比、年份、人数、金额、比例；
- 删除所有研究/调查/报告/专家/科学家等权威引述（study/research/survey/report/according to/experts/scientists 及法语对应）；
- 删除「de plus en plus / increasingly / more and more / des milliers / des millions / thousands of / millions of / hundreds of / une large majorité / several provinces」等趋势与规模断言；
- 不得新增任何具体事实或数据；
- 需要例子时，只用明确标注的假设句（Imaginez / Supposez / Imagine / Suppose），且不给数字；
- 用一般性因果推理（car → ce qui entraîne / because → which leads to）替代。

其余句子尽量原样保留。两篇都要通篇纯语言：FR 不含英文，EN 不含法语（专有名词除外）。

只输出下面格式，不要解释、不要代码块：
<<<FR>>>
（法语全文）
<<<EN>>>
（英语全文）
"""

RISK_RES = (convert._STAT_RE, convert._AUTHORITY_RE, convert._VAGUE_RE,
            convert._TREND_RE, convert._SPELLED_STAT_RE)


def risk_score(text):
    return sum(len(r.findall(text or "")) for r in RISK_RES)


def parse_repair(raw):
    t = (raw or "").replace("```", "")
    m = re.search(r"<<<\s*FR\s*>>>(.*?)<<<\s*EN\s*>>>(.*)", t, re.S | re.I)
    if not m:
        return "", ""
    return m.group(1).strip(), m.group(2).strip()


def extract_pair(body):
    m = re.search(r"\*\*Français\*\*\s*(.*?)\s*\*\*English\*\*\s*(.*)", body, re.S)
    if m:
        return m.group(2).strip(), m.group(1).strip()
    m = re.search(r"\*\*English\*\*\s*(.*?)\s*\*\*Français\*\*\s*(.*)", body, re.S)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "", ""


def rewrite(en, fr):
    if risk_score(en) + risk_score(fr) == 0:
        return en, fr, True
    best, best_sc = (en, fr), risk_score(en) + risk_score(fr) + 1
    for _ in range(3):
        raw = convert.chat(REPAIR_SYSTEM, f"<<<FR>>>\n{fr}\n<<<EN>>>\n{en}",
                           max_tokens=8192, temperature=0.2)
        new_fr, new_en = parse_repair(raw)
        if not new_en or not new_fr:
            continue
        if convert._wc(new_en) < 400 or convert._wc(new_fr) < 400:
            continue
        new_en = convert._fit_lang(new_en, "英文")
        new_fr = convert._fit_lang(new_fr, "法语")
        sc = risk_score(new_en) + risk_score(new_fr)
        sc += 0 if convert._in_range(new_en) else 1
        sc += 0 if convert._in_range(new_fr) else 1
        sc += 2 if convert._bleed_en(new_en) else 0
        if sc < best_sc:
            best, best_sc = (new_en, new_fr), sc
        if sc == 0:
            break
    return best[0], best[1], best_sc == 0


def repair_file(path):
    md = path.read_text(encoding="utf-8")
    lines = md.splitlines()
    out, i = [], 0
    changed = 0
    while i < len(lines):
        if not lines[i].startswith("## "):
            out.append(lines[i])
            i += 1
            continue
        header = lines[i]
        j = i + 1
        while j < len(lines) and not lines[j].startswith("## "):
            j += 1
        section = "\n".join(lines[i + 1:j]).strip("\n")
        if "范文" not in header:
            out.append(header)
            out.append("")
            out.extend(section.splitlines())
            i = j
            continue
        body = section.split("### ", 1)[0].strip("\n")
        rest = ("### " + section.split("### ", 1)[1]).strip() if "### " in section else ""
        en, fr = extract_pair(body)
        if not en or not fr:
            out.extend(lines[i:j])
            i = j
            continue
        new_en, new_fr, ok = rewrite(en, fr)
        if (new_en, new_fr) != (en, fr):
            changed += 1
        rebuilt = ["**Français**", "", new_fr, "", "**English**", "", new_en]
        den, dfr = convert.build_debrief(new_en, new_fr)
        if den or dfr:
            rest = "\n".join(convert._fmt_debrief(den, dfr, fr_first=True)).strip()
        out.append(header)
        out.append("")
        out.extend(rebuilt)
        if rest:
            out.append("")
            out.extend(rest.splitlines())
        if not ok:
            print("  [告警] 仍有高风险表述")
        i = j
    if changed:
        path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
    print(f"{'[修复]' if changed else '[跳过]'} {path.name}  改 {changed} 节")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    files = [Path(a) for a in args] if args else sorted(Path("01-Inbox").glob("*quebec*.md"))
    for f in files:
        repair_file(f)
    print("完成。")


if __name__ == "__main__":
    main()
