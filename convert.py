#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
convert.py — 第 2 步「三语导读」：读 data/*.json 辩题 → DeepSeek 三语导读 + 翻译 → 写本地 + 思源

用法：
    python convert.py                 # 处理 data/ 下所有未处理的辩题（逐条过 LLM）
    python convert.py <文件.json>      # 只处理单个辩题

产出（每篇笔记 = 上半部分三语导读 + 下半部分英文原文 + 中文/法语翻译）：
    - 本地 01-Inbox/YYYY-MM-DD_[来源]_标题.md
    - 思源 独立项目区/Debate/01-Inbox/<同名>   （同步写入）
    - output/converted.json                    去重状态

LLM：DeepSeek 云端（api.deepseek.com），key 从 .env 读。依赖：仅标准库。
"""

import json
import re
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

# Windows 控制台默认 GBK，打印中文会崩；强制 stdout/stderr 用 UTF-8
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

BASE = Path(__file__).parent
DATA_DIR = BASE / "data"
INBOX_DIR = BASE / "01-Inbox"
CONVERTED_FILE = BASE / "output" / "converted.json"
ENV_FILE = BASE / ".env"

# 思源笔记：Debate 文档树在「独立项目区」笔记本下（notebook ID 复用 sec5 的）
SIYUAN_NOTEBOOK = "20260524205320-6lw22zq"
SIYUAN_TREE = "Debate"
SIYUAN_INBOX = "01-Inbox"

MAX_POINT_CHARS = 400       # 导读里每个论点正文传给 LLM 的最大长度（只需核心逻辑）
MAX_INTRO_CHARS = 1500      # 翻译背景时传入的最大长度
MAX_BLOCK_CHARS = 1200      # 翻译单个论点（标题+正文+反驳）的最大长度


def load_env(path):
    env = {}
    if path.exists():
        for ln in path.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("#") or "=" not in ln:
                continue
            k, v = ln.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


ENV = load_env(ENV_FILE)
SIYUAN = {
    "base_url": ENV.get("SIYUAN_BASE_URL", "http://localhost:6806"),
    "token": ENV.get("SIYUAN_TOKEN", ""),
    "notebook": SIYUAN_NOTEBOOK,
}


def build_llm():
    env = load_env(ENV_FILE)
    return {
        "base_url": env.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        "api_key": env.get("DEEPSEEK_API_KEY", ""),
        "model": env.get("DEEPSEEK_MODEL", "deepseek-chat"),
        "temperature": 0.2,
    }


LLM = build_llm()

# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------
SOURCE_NAMES = {
    "procon": "Britannica ProCon",
    "idebate": "iDebate Debatabase",
    "quebec": "Quebec 题库",
}

SYSTEM_PROMPT = """你是魁北克省 Secondary 5（高中五年级）学生的英语/法语议论文（argumentative essay / texte argumentatif）辅导老师。学生备考魁省省考，希望同时用三种语言（法语 / 英语 / 中文）理解辩题。

下面提供学生从辩论网站收集的一个英文辩题素材（含背景 + 正反论点）。

你的任务：写一段「三语导读」，帮学生快速理解辩题、掌握正反论点。每条内容都要用三种语言各写一遍，三种语言表达同一个意思。只输出导读正文的 Markdown（不含一级标题和元信息，那由脚本另加）。不要输出解释文字、不要 JSON、不要用 ``` 代码块包裹。

严格按下面的结构写。每条要点用三行（- 中 / - EN / - FR），要点之间空一行：

### 议题速览

- 中：用一句话概括这个辩题在争什么。
- EN：……
- FR：……

### 正方立场

- 中：正方要点1（概括，不逐字翻译，抓核心逻辑）。
- EN：……
- FR：……

- 中：正方要点2……
- EN：……
- FR：……

（正方概括 3~5 条）

### 反方立场

（同样 3~5 条，格式同上，每条三行 - 中 / - EN / - FR）

### 写作借鉴

- EN：原文里能直接套进议论文的英文句型1。
- 中：上面这句英文的中文翻译。
- 法：上面这句英文的法语翻译。
- 用法：用中文一句话说明这个句型的用途（如「引出论点」「让步转折」「总结」）。

- EN：英文句型2……
- 中：……
- 法：……
- 用法：……

（给 2~3 条）

要求：
- 中文、英文、法语都要通俗，面向中学生，少堆术语。
- 「写作借鉴」里的英文句型必须来自原文论点，不编造；中、法两行必须是该句的逐句翻译（不是解释用途）。
- 法语句子自然即可（魁北克或法国法语均可）。
- 每个小标题与前后正文之间空一行。"""

ESSAY_SYSTEM = """你是魁北克 Secondary 5 议论文（texte argumentatif）写作辅导老师，精通 MEQ 评分标准：Critère 1（内容与深度，30 分）、Critère 2（结构与连贯）、Critère 4（语言规范）。学生会把你写的范文当模板备考。请写两篇达到 A 级、C1 水平的完整议论文范文：

【最高优先级 · 只用简报里的事实】
- 文中每一个具体数字/机构/案例/事件，都必须能在下方的「辩题简报」里找到；**简报里没有的，一律不写、不编**。
- 尤其**禁止编造具体案例或事件**（如「某地一位女性因…而死」/「in one widely reported case…」/「有报道称…」）——这类"看似真实"的杜撰最致命，比笼统还糟。
- 需要具象场景时，只能用「Imaginez… / Supposez… / 假设…」**明确标为假设**，或引用简报里的真实数据；不得把假设伪装成已发生的事实。
- 写完自查：文中每一处具体信息，是否都能在简报里找到？找不到的，删掉或改成明确的假设句。

1. **英文范文（EN）**
2. **法语范文（FR）**：用法语**独立撰写**（不是英文逐句翻译）。

两篇结构一致：**恰好 4 段** = 引言（背景 + 明确 thesis）+ 论述① + 论述② + 结论。

【只写 2 个论点】绝不超过 2 个；写 3 个会「只列举不深入」，Critère 1 必失 A。每个正文段要把论点讲透。

【篇幅预算（英文 words 与法语 mots 都照此分配）】引言 70–90，**每个正文段 150–180（不得超过 180）**，结论 60–80；全篇 480–520。写完**逐段**数字数，任何一段超上界都当场压缩，再输出。

【每个正文段按 A-P-E-E-L 展开】
- P 论点句（D'abord… / Ensuite…）；
- E **深入推导 Approfondir**：解释「为什么」，写出完整因果链 **A → car B → ce qui entraîne C**（连接词 car / parce que / ce qui entraîne / ainsi / donc），不要停在现象陈述；
- E **具象化 Personnaliser**：至少一个正文段用有画面感的**具体现实事例或数据**（把抽象大话换成能「看见」的细节；**不要写私人琐事叙事**）；
- L 一句收束回扣 thesis。

【事实红线（最重要，违反即不合格）】
- **能用的事实**：只限本题 dossier（正方/反方论点）里出现的真实数据、机构、事件；用得上就引用，用不上就不写。
- **能写的假设**：`Imaginez…` / `Supposez…` 这类**明确标为假设**的画面（供 Personnaliser），但不得伪装成统计数据。
- **禁止编造数字/趋势**：① 任何具体数字/比例（如「每年 X 万人」「Y%」）；② 任何「de plus en plus… / 日益严重」的趋势断言；③ 用「成千上万…」这类空洞量词当论据去暗示规模；④ 把议题生搬到「我们省 / 魁北克 / 我们国家」这类未经 dossier 支持的前提上。
- **空洞量词不得用来写题材群体**：凡涉及本题当事群体或地方（用户、学生、家庭、工作者、魁北克人…），**连开头点题、背景铺垫都不例外**，都不得写「des milliers de… / des millions de… / 成千上万 / thousands of / millions of」——除非 dossier 里就有这个数字。要写规模就引用 dossier 的真实数据，否则改写成「de nombreux / many / 许多」或直接省略。
- **要写足真数据**：dossier 里的具体数字、机构、事件要尽量引用并写具体（如「0.46 vs 22.3/10 万」「1/50 宫外孕」），**不要用「许多 / 大量 / 更低」这类模糊说法把它替掉**——Critère 1 评的正是「扎根现实」的论证，模糊化等于主动丢分。
- **禁止断言「正在发生的本地危机」（现状红线）**：不得用现在时断言某个坏事**正在发生**，除非 dossier 明确支持。把赌注改写成**条件式 / 一般原则**：《Toute loi qui restreindrait ce droit aurait pour effet de…》《若某政策限制…，其后果将是…》。
- 与其编一个唬人的数字，不如把因果链（car → ce qui entraîne）讲透——评的是论证深度，不是耸动程度。

【Modalisation 情态色彩】适度加入情态表达以显立场与确信度：情态动词（devoir / pouvoir / il faut）、情态副词/形容词（incontestablement, inévitablement, il est inacceptable de…, crucial）。

【语言】C1、haute tenue de langue：词汇高级但自然，句式多变，衔接顺畅；法语地道（魁北克或法国法语均可）。**EN 范文通篇纯英文，FR 范文通篇纯法语，互不混入。**

只输出下面这种格式，不要任何解释文字，不要用 ``` 代码块包裹：

<<<EN>>>
（英文范文全文，段落之间空一行）
<<<FR>>>
（法语范文全文，段落之间空一行）

要求：
- 紧扣辩题；**字数硬性范围：英文正文与法语正文都 480–520（约 500）**，写完自己数一遍，不足或超出都增删到范围内再输出。
- 不要小标题、不要编号列表、不要在文中出现「AI」「范文」等字样，就是两篇能直接提交的连贯文章。"""


LETTER_SYSTEM = """你是魁北克 Secondary 5 公开信（lettre ouverte）写作辅导老师，精通 MEQ 评分标准：Critère 1（内容与深度，30 分）、Critère 2（结构）、Critère 3（体裁与修辞）、Critère 4（语言规范）。学生会把你写的范文当模板备考。请写两封达到 A 级、C1 水平的完整**公开信**：

【最高优先级 · 只用简报里的事实】
- 文中每一个具体数字/机构/案例/事件，都必须能在下方的「辩题简报」里找到；**简报里没有的，一律不写、不编**。
- 尤其**禁止编造具体案例或事件**（如「某地一位女性因…而死」/「in one widely reported case…」/「有报道称…」）——这类"看似真实"的杜撰最致命，比笼统还糟。
- 需要具象场景时，只能用「Imaginez… / Supposez… / 假设…」**明确标为假设**，或引用简报里的真实数据；不得把假设伪装成已发生的事实。
- 写完自查：文中每一处具体信息，是否都能在简报里找到？找不到的，删掉或改成明确的假设句。

1. **英文公开信（EN）**
2. **法语公开信（FR）**：独立撰写，不是英文逐句翻译。

【体裁：公开信】
- 第一行只写收件人称呼：按辩题自选一个恰当的官方收件人。**EN 信用英文称呼**（To the Minister of Health, / Dear Mr./Madam Minister,）；**FR 信用法语称呼**（Monsieur le Ministre / Madame la Ministre / Monsieur le Maire…）。称呼的性别在全篇保持一致，不得中途改性别或换语言。
- 全篇与收件人对话：**全篇至少 3–4 次点出收件人头衔**（不能只在开头一次）。
- 少用 Je：用 **Nous** 代表集体发声（Nous, jeunes du Québec… / We, the students…），用 **Vous / You** 锁住收件人的责任（Vous vs Nous）。

【结构：恰好 4 段】
- P1 引言（70–90 词）：背景 + 明确立场 + 呼应收件人（C'est pourquoi nous nous adressons à vous…）。
- P2 论述①（150–180 词，**不得超 180**）：一个论点，按 A-P-E-E-L 展开。
- P3 论述②（150–180 词，**不得超 180**）：另一个论点，按 A-P-E-E-L 展开。
- P4 结论（60–80 词）：重申立场 + Anaphore 或强对比 + 命令式行动呼吁。
写完**逐段**数字数，任何一段超上界都当场压缩。

【只写 2 个论点】绝不超过 2 个；写 3 个会「只列举不深入」，Critère 1 必失 A。

【A-P-E-E-L（每个主体段）】
- P 论点句（D'abord… / Ensuite…）；
- E **深入推导 Approfondir**：解释「为什么」，写出完整因果链 **A → car B → ce qui entraîne C**（car / parce que / ce qui entraîne / ce qui pousse / ainsi / donc），不要停在现象陈述；
- E **具象化 Personnaliser**：用有画面感的具体现实场景（**Imaginez… / Vous avez certainement déjà observé…** + 具体的人/动作/地点），把收件人拉进画面；不写私人琐事；
- I **呼应与反问 Interpellation + Interrogation rhétorique**：插一句带情态色彩的质问（Monsieur le Ministre, pouvez-vous vraiment… ?）；
- L 一句有力收束。

【事实红线（最重要，违反即不合格）】
- **能用的事实**：只限本题 dossier（正方/反方论点）里出现的真实数据、机构、事件；用得上就引用，用不上就不写。
- **能写的假设**：`Imaginez…` / `Supposez…` 这类**明确标为假设**的画面，但不得伪装成统计数据。
- **禁止编造数字/趋势**：① 任何具体数字/比例（如「每年 X 万名女性」「Y%」）；② 任何「de plus en plus précaires / 日益危险」的趋势断言；③ 用「des milliers de femmes / 成千上万」这类空洞量词当论据去暗示规模。
- **空洞量词不得用来写题材群体**：凡涉及本题当事群体或地方（用户、学生、家庭、工作者、魁北克人…），**连开头点题、背景铺垫都不例外**，都不得写「des milliers de… / des millions de… / 成千上万 / thousands of / millions of」——除非 dossier 里就有这个数字。要写规模就引用 dossier 的真实数据，否则改写成「de nombreux / many」或直接省略。**尤其不得生搬到「au Québec / les Québécois / 我们省」**。
- **要写足真数据**：dossier 里的具体数字、机构、事件要尽量引用并写具体（如「0,46 vs 22,3/100 000」「1/50 宫外孕」「占妊娠死亡 10%」），**不要用「de nombreuses / beaucoup de / nettement inférieur」这类模糊说法把它替掉**——Critère 1 评的正是「扎根现实」的论证，模糊化等于主动丢分。
- **禁止断言「正在发生的本地危机」（现状红线）**：不得用现在时断言"我们省 / 我们的社会里某个坏事**正在发生**"（例：堕胎在魁北克合法可及，就不能写「我们省的堕胎权正受威胁」「这些服务每天受威胁」）——除非 dossier 明确支持。
- **改用「条件式 / 倡议式」来讲危机**：把赌注写成**一旦发生**或**尚待决定**——《Si un gouvernement restreignait cet accès…》《Toute loi qui restreindrait ces soins…》《Should such a measure be proposed…》；收件人的「要求」针对**一件尚待决定的事**（拒绝该法案、不要采纳该政策），而不是「停止你正在造成的错误」。
- 与其编一个唬人的开场，不如开门见山点明争议、抛出立场与原则——评的是论证深度，不是耸动程度。

【修辞工具（每段精选 1–2 个，别堆砌）】
- Interrogation rhétorique：答案显然的反问，揭露矛盾/不作为；
- Impératif：结论段用命令式收尾（Agissez… / Cessez de… / Prenez vos responsabilités !）；
- Appel aux valeurs：提醒收件人的职责或承诺（En tant que Ministre, votre devoir est de… / Vous avez promis…）；
- Anaphore：结论段可重复句首制造节奏（C'est pour notre santé… C'est pour notre avenir…）。

【Modalisation 情态色彩】每个主体段 **≥2 个情态副词/形容词 + ≥1 个情态动词**：
- 情态动词：devoir / pouvoir / vouloir / savoir / falloir；
- 褒贬形容词：inacceptable, scandaleux, déplorable, alarmant, aberrant / indispensable, crucial, salutaire；
- 确信副词：incontestablement, assurément, inévitablement, sans aucun doute；强度副词：extrêmement, particulièrement, absolument；
- 视语境可用条件式（Vous devriez… / Comment pourrions-nous…）表委婉劝诫或讽刺。

【语言】C1、haute tenue de langue：词汇高级但自然，句式多变，衔接顺畅；法语地道（魁北克或法国法语均可）。

【语言隔离（红线）】
- **EN 信必须通篇纯英文**：收件人称呼、Anaphore、反问、命令式全部用英文，**不得混入任何法语单词或句子**。
- **FR 信必须通篇纯法语**，不得混入英文。
- 上文所有法语例句（Monsieur le Ministre… / C'est pour… / Agissez…）**仅示范 FR 信**；EN 信请自行写成英文对应（Minister, can you…? / It is for… that we speak. / Act now…）。

只输出下面这种格式，不要任何解释文字，不要用 ``` 代码块包裹：

<<<EN>>>
（英文公开信全文：第一行收件人称呼，空一行接正文，段间空一行）
<<<FR>>>
（法语公开信全文：第一行收件人称呼，空一行接正文，段间空一行）

要求：
- **字数硬性范围：英文正文与法语正文都 480–520（约 500）**。写完自己数一遍，不足或超出都增删到范围内。
- 不要小标题、不要编号列表、不要在文中出现「AI」「范文」等字样，就是两封能直接提交的连贯公开信。"""


DEBRIEF_SYSTEM = """你是魁北克 Secondary 5 法语/英语写作辅导老师，熟悉 MEQ 评分标准（Critère 1 内容与深度、Critère 2 结构、Critère 3 体裁与修辞、Critère 4 语言）。下面给你同一篇范文的英文版与法语版。请**分别**对两篇写一份「范文精讲」，帮学生把这篇的写法迁移到自己的作文里。

每篇都分三部分（用中文讲解，摘句保留原文）：

**结构分析**：2–3 句，说明它怎么组织——几段、每段职能、用了哪些体裁工具（如 Interpellation 呼应收件人、Anaphore 首语重复、因果链 Approfondir、Modalisation 情态色彩）。

**好词好句型**：摘 3–4 处高分词句，每条格式为：
- 《原文摘句》— 中文说明它好在哪里 + 可以套用到什么场景（如「引言抛立场」「因果推导」「反问施压」「结论呼吁」）。

**重点难点**：指出 2–3 个学生易错的语法/语用点，结合本句原文讲清（例如：ce qui 关系从句、情态动词 devoir/pouvoir 的语气、vous/nous 人称对立、条件式的委婉或讽刺、虚拟式）。

要求：
- 摘句必须**逐字来自范文**，绝不编造；宁可少也不要错。
- 全部用中文讲解，摘句保留原文；面向中学生，简明、可操作。
- 只讲「怎么用、难在哪」，不要打分或泛泛夸奖。

只输出下面这种格式，不要任何解释文字，不要用 ``` 代码块包裹：

<<<EN>>>
（英文版精讲：结构分析 / 好词好句型 / 重点难点）
<<<FR>>>
（法语版精讲：结构分析 / 好词好句型 / 重点难点）"""


LENGTH_FIT_ADD = ("**必须真正增加词数**：在合适位置补充**完整句子**——每个主体段再各加 1 处"
                  "具体论据（优先用素材里已有的数据）或把一句因果推导展开。不要注水、不要重复、不要堆形容词。")
LENGTH_FIT_CUT = ("**必须真正减少词数**：优先**删掉完整的句子或从句**（最不重要的例子、重复的修饰），"
                  "并适度合并长句；不要只是换同义词。")

LENGTH_FIT_SYSTEM = """你是{lang}写作助手。这篇文章现在约 {n} 词，需要改写成**约 {target} 词**——也就是说，要{direction}约 {diff} 词。

{rule}

- 不改变立场，不新增/删减论点，保留原有的四段结构与因果链。
- 写完自己再数一遍，确保接近 {target} 词。

只输出改写后的{lang}全文，不要任何解释文字，不要用 ``` 代码块包裹。"""


TRANSLATE_SYSTEM = """你是翻译助手。把下面每个编号段落分别翻译成中文（简体）和法语（自然、标准）。翻译忠实、通顺，面向中学生。

严格只输出一个 JSON 对象，不要输出任何解释文字，不要用 ``` 包裹：
{"items":[{"zh":"中文翻译","fr":"traduction française"}, ...]}

items 的数量必须与输入段落数量一致、顺序一致。空段落也要输出 {"zh":"","fr":""} 占位。"""


# ---------------------------------------------------------------------------
# LLM 调用（OpenAI 兼容，纯标准库）
# ---------------------------------------------------------------------------
def _post(url, payload, headers, timeout=600):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def chat(system, user, max_tokens=4096, temperature=None):
    url = LLM["base_url"].rstrip("/") + "/chat/completions"
    payload = {
        "model": LLM["model"],
        "temperature": LLM["temperature"] if temperature is None else temperature,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    out = _post(url, payload, {
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Bearer {LLM['api_key']}",
    })
    msg = out["choices"][0]["message"]
    return msg.get("content") or msg.get("reasoning_content") or ""


def extract_markdown(text):
    text = text.strip()
    m = re.search(r"```(?:markdown|md)?\s*\n(.*?)\n```", text, re.S)
    if m:
        return m.group(1).strip()
    return text


def extract_json(text):
    text = text.strip()
    m = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.S)
    if m:
        text = m.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("模型未返回 JSON")
    return json.loads(text[start:end + 1])


# ---------------------------------------------------------------------------
# 读取 / 翻译 / 构建 markdown
# ---------------------------------------------------------------------------
def slugify(s):
    s = re.sub(r'[\\/:*?"<>|]+', "_", s).strip()[:80]
    return s or "untitled"


def point_text(p):
    """把一个论点拼成一段英文（标题 + 正文 + 反驳），供翻译。"""
    parts = []
    if p.get("title"):
        parts.append(p["title"].strip())
    if p.get("body"):
        parts.append(p["body"].strip())
    if p.get("counterpoint"):
        parts.append("Counterpoint: " + p["counterpoint"].strip())
    txt = "\n\n".join(parts)
    if len(txt) > MAX_BLOCK_CHARS:
        txt = txt[:MAX_BLOCK_CHARS].rstrip() + " …"
    return txt


def _incomplete(block, tr):
    """判断译文是否明显不完整：空，或长原文只回了很短的中/法（多半只译了标题）。

    批量翻译偶发会漏译或截断，且回的是「非空但只有标题」的结果——只在为空时兜底会漏掉，
    所以要按长度比例再卡一道。
    """
    if not tr.get("zh") or not tr.get("fr"):
        return True
    if len(block) < 400:
        return False
    return len(tr["zh"]) < 120 or len(tr["fr"]) < 200


def translate_blocks(blocks):
    """把若干英文段落批量翻译成 [{zh, fr}]，顺序与输入一致。

    批量翻译偶尔会丢 zh/fr 或只译标题；对不完整的段落逐个重译，且只接受更长的结果。
    """
    if not blocks:
        return []
    out = [{"zh": "", "fr": ""} for _ in blocks]
    try:
        user = "\n\n".join(f"【{i}】\n{b.strip()}" for i, b in enumerate(blocks, 1))
        raw = chat(TRANSLATE_SYSTEM, user, max_tokens=8192)
        items = extract_json(raw).get("items", [])
        for i in range(len(blocks)):
            it = items[i] if i < len(items) else {}
            out[i] = {
                "zh": (it.get("zh") or "").strip(),
                "fr": (it.get("fr") or "").strip(),
            }
    except Exception:
        pass

    for i, b in enumerate(blocks):
        if not _incomplete(b, out[i]):
            continue
        for _ in range(3):
            try:
                raw = chat(TRANSLATE_SYSTEM, f"【1】\n{b.strip()}", max_tokens=4096)
                items = extract_json(raw).get("items", [])
                it = items[0] if items else {}
                zh = (it.get("zh") or "").strip()
                fr = (it.get("fr") or "").strip()
                if len(zh) > len(out[i]["zh"]):
                    out[i]["zh"] = zh
                if len(fr) > len(out[i]["fr"]):
                    out[i]["fr"] = fr
                if not _incomplete(b, out[i]):
                    break
            except Exception:
                continue
    return out


def fmt_intro(intro_en, tr):
    lines = ["## 📖 背景 Background", "", "**English**", "", intro_en.strip()]
    if tr.get("zh"):
        lines += ["", "**中文**", "", tr["zh"].strip()]
    if tr.get("fr"):
        lines += ["", "**Français**", "", tr["fr"].strip()]
    return "\n".join(lines)


def fmt_point(p, tr):
    """渲染一个论点：英文原文 + 中文 + 法语翻译。tr = {'zh','fr'}。"""
    lines = [f"### {p.get('title', '').strip()}", "", "**English**"]
    if p.get("body"):
        lines += ["", p["body"].strip()]
    if p.get("counterpoint"):
        lines += ["", f"**反驳 Counterpoint**：{p['counterpoint'].strip()}"]
    if tr.get("zh"):
        lines += ["", "**中文**", "", tr["zh"].strip()]
    if tr.get("fr"):
        lines += ["", "**Français**", "", tr["fr"].strip()]
    return "\n".join(lines)


def build_note(item, guide_md, intro_tr, pro_trs, con_trs,
               essay=None, letter=None):
    title = item.get("title", "").strip()
    source = item.get("source", "")
    source_name = SOURCE_NAMES.get(source, "iDebate Debatabase")
    url = item.get("url", "")
    date = datetime.now().strftime("%Y-%m-%d")
    category = item.get("category", "其他")
    langs = "法·英·中（法语优先）" if source == "quebec" else "英·中·法"

    L = [f"# {title}", ""]
    if item.get("title_en") and item["title_en"].strip() != title:
        L += [f"*{item['title_en'].strip()}*", ""]
    meta = [f"**元信息**：{langs}", f"来源：{source_name}", f"分类：{category}"]
    if url:
        meta.append(f"[原文]({url})")
    meta.append(date)
    L.append("> " + " | ".join(meta))
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 🎯 三语导读")
    L.append("")
    L.append(guide_md)
    L.append("")

    if item.get("intro"):
        L.append(fmt_intro(item["intro"].strip(), intro_tr))
        L.append("")

    if item.get("pro"):
        L.append("## ✅ 正方论点 Pros")
        L.append("")
        for i, p in enumerate(item["pro"]):
            tr = pro_trs[i] if i < len(pro_trs) else {}
            L.append(fmt_point(p, tr))
            L.append("")

    if item.get("con"):
        L.append("## ❌ 反方论点 Cons")
        L.append("")
        for i, p in enumerate(item["con"]):
            tr = con_trs[i] if i < len(con_trs) else {}
            L.append(fmt_point(p, tr))
            L.append("")

    fr_first = source == "quebec"
    if essay and (essay[0] or essay[1]):
        L.append(fmt_essays(*essay, fr_first=fr_first))
        L.append("")

    if letter and (letter[0] or letter[1]):
        L.append(fmt_letters(*letter, fr_first=fr_first))
        L.append("")

    if item.get("sources"):
        L.append("## 📚 引用来源 Sources")
        L.append("")
        L.append(item["sources"].strip())
        L.append("")

    return "\n".join(L)


def build_user_prompt(item):
    """把辩题精简后拼给 LLM 生成导读（每个论点截断）。"""
    parts = [f"辩题：{item.get('title', '').strip()}"]
    if item.get("intro"):
        parts.append(f"\n背景：{item['intro'][:600]}")
    if item.get("pro"):
        parts.append("\n【正方论点】")
        for p in item["pro"]:
            parts.append(f"- {p.get('title', '').strip()}：{p.get('body', '')[:MAX_POINT_CHARS]}")
    if item.get("con"):
        parts.append("\n【反方论点】")
        for p in item["con"]:
            parts.append(f"- {p.get('title', '').strip()}：{p.get('body', '')[:MAX_POINT_CHARS]}")
    return "\n".join(parts)


MAX_ESSAY_INTRO = 1600      # 范文简报里背景的最大长度（原文约 1500，基本全给）
MAX_ESSAY_BODY = 2400       # 范文简报里每个论点的摘要长度（原文最多约 2200，全给，避免数据被截断）

STRICT_ADDENDUM = """

【本题特别约束（违反即不合格）】
- 本题简报没有提供任何统计数据、调查、研究或专家引述。EN 与 FR 全文都不得出现：阿拉伯数字、百分比、年份、具体人数/金额/比例；也不得出现 study/research/survey/report/according to/experts/scientists 或其法语对应（étude, enquête, recherche, selon, experts, scientifiques）。
- 不得使用「de plus en plus / increasingly / more and more / des milliers / des millions / thousands of / millions of / hundreds of / une large majorité / several provinces」等趋势、规模或未经支持的概括。
- 需要具象例子时，只能用明确标注的假设句：Imaginez… / Supposez… / Imagine… / Suppose…，且不得给出数字。
- 用一般性因果推理（car → ce qui entraîne）代替数据；评的是论证深度，不是数字。"""


_STAT_RE = re.compile(r"\b\d[\d ,.]*\b|\b\d+(?:[.,]\d+)?\s*%|\b(?:percent|pour cent)\b", re.I)
_AUTHORITY_RE = re.compile(
    r"\b(?:according to|selon)\b"
    r"|\b(?:stud(?:y|ies)|research|surveys?|reports?)\b[^.]{0,80}?"
    r"\b(?:show|shows|suggest|suggests|find|finds|found|indicate|indicates|"
    r"report|reports|estimate|estimates|reveal|reveals|point|points)\b"
    r"|\b(?:a|an|recent|new|several|numerous|many|une?|plusieurs|de nombreuses?)\s+"
    r"(?:study|survey|report|étude|enquête|recherche)s?\b"
    r"|\b(?:experts?|scientists?|researchers?|scientifiques?|chercheurs?)\b"
    r"|\b(?:études?|enquêtes?|recherches?)\b[^.]{0,80}?"
    r"\b(?:montrent|montre|révèlent|révèle|indiquent|indique|suggèrent|suggère|"
    r"estiment|estime|confirment|confirme)\b",
    re.I,
)
_VAGUE_RE = re.compile(
    r"\b(?:des milliers|des millions|millions? of|thousands? of|hundreds? of)\b", re.I)
_TREND_RE = re.compile(
    r"\b(?:de plus en plus|increasingly|more and more)\b"
    r"|\b(?:within|in)\s+(?:barely|only|just)?\s*(?:a few|two|three|several)\s+years\b",
    re.I,
)
_SPELLED_STAT_RE = re.compile(
    r"\b(?:nearly|about|around|more than|less than|fewer than|almost)\s+"
    r"(?:half|a third|two thirds|one in (?:two|three|four|five|ten))\b"
    r"|\bone in (?:two|three|four|five|ten)\b"
    r"|\b(?:large|vast|clear)\s+majority\b"
    r"|\bseveral\s+(?:provinces|countries|regions)\b",
    re.I,
)


def risky_facts(text):
    """严格模式下检查「编造事实」：数字、研究引述、模糊规模、趋势断言。"""
    if not text:
        return False
    return any(r.search(text) for r in
               (_STAT_RE, _AUTHORITY_RE, _VAGUE_RE, _TREND_RE, _SPELLED_STAT_RE))


def build_essay_prompt(item):
    """范文只喂「精简简报」：辩题 + 背景摘要 + 论点标题与摘要，省 token、少截断。"""
    parts = [f"辩题：{item.get('title', '').strip()}"]
    if item.get("category"):
        parts.append(f"分类：{item['category']}")
    if item.get("intro"):
        parts.append(f"\n背景：{item['intro'][:MAX_ESSAY_INTRO]}")
    for label, key in (("正方主要论点", "pro"), ("反方主要论点", "con")):
        pts = item.get(key) or []
        if pts:
            parts.append(f"\n【{label}】")
            for p in pts:
                parts.append(f"- {p.get('title', '').strip()}：{p.get('body', '')[:MAX_ESSAY_BODY]}")
    if item.get("source") == "quebec":
        parts.append(STRICT_ADDENDUM)
    return "\n".join(parts)


def parse_essays(text):
    """从 <<<EN>>> … <<<FR>>> … 分隔里取出两篇范文。"""
    t = (text or "").replace("```", "")
    m = re.search(r"<<<\s*EN\s*>>>(.*?)<<<\s*FR\s*>>>(.*)", t, re.S | re.I)
    if not m:
        return "", ""
    return m.group(1).strip(), m.group(2).strip()


def _tidy_list(text):
    """在紧跟非空、非列表行的 `- ` 列表项前补一个空行。

    LLM 常把小标题（如「**好词好句型**」）与紧随的 `- 例句` 直接相连、中间不留空行，
    Python-Markdown 因此不识别为列表，整段挤成一坨。这里统一补齐空行。
    """
    out, prev = [], None
    for line in text.split("\n"):
        if (re.match(r"\s*[-*]\s+", line) and prev is not None
                and prev.strip() and not re.match(r"\s*[-*]\s+", prev)):
            out.append("")
        out.append(line)
        prev = line
    return "\n".join(out)


def _fmt_debrief(en, fr, fr_first=False):
    lines = ["### 🔍 范文精讲", ""]
    order = [("Français", fr), ("English", en)] if fr_first else [("English", en), ("Français", fr)]
    for label, text in order:
        if text:
            lines += [f"**{label}**", "", _tidy_list(text.strip()), ""]
    return lines


def _fmt_pair(en, fr, den="", dfr="", fr_first=False):
    lines = []
    order = [("Français", fr), ("English", en)] if fr_first else [("English", en), ("Français", fr)]
    for label, text in order:
        if text:
            lines += [f"**{label}**", "", text.strip(), ""]
    if den or dfr:
        lines += _fmt_debrief(den, dfr, fr_first)
    return lines


def fmt_essays(en, fr, den="", dfr="", fr_first=False):
    lines = ["## ✍️ 范文 · 议论文 Model Essay (C1)", ""]
    lines += _fmt_pair(en, fr, den, dfr, fr_first)
    return "\n".join(lines).rstrip()


def _strip_artifact(text):
    """去掉模型偶尔混进精讲正文的分隔标记与占位说明。"""
    text = re.sub(r"(?m)^<<<(?:FR|EN|END)>>>.*$\n?", "", text or "")
    text = re.sub(r"(?m)^（(?:法语版|英文版)精讲：[^\n]*）\s*$\n?", "", text)
    text = re.sub(r"(?m)^（说明：[^\n]*）\s*$\n?", "", text)
    return text.strip()


def build_debrief(en, fr):
    """对一篇范文（EN+FR）生成精讲：结构分析 / 好词好句型 / 重点难点。

    精讲要分别覆盖 EN 与 FR 两版、且摘句较长，容易顶到 token 上限而被截断
    （截断后拿不到 <<<FR>>> 标记 → 整段丢失），所以给足 token 并失败重试一次。
    """
    if not en and not fr:
        return "", ""
    payload = f"<<<EN>>>\n{en}\n<<<FR>>>\n{fr}"
    for _ in range(2):
        raw = chat(DEBRIEF_SYSTEM, payload, max_tokens=8000)
        den, dfr = parse_essays(raw)
        den, dfr = _strip_artifact(den), _strip_artifact(dfr)
        if den or dfr:
            return den, dfr
    return "", ""


WORD_RE = re.compile(r"[A-Za-zÀ-ÿ'’-]+")
LEN_LO, LEN_HI = 480, 520   # 目标字数区间（英文 words / 法语 mots 统一「约 500」）


def _wc(text):
    return len(WORD_RE.findall(text or ""))


def _valid(en, fr):
    """两篇都在合理长度内（排除空回或跑飞的长文）。"""
    return bool(en) and bool(fr) and 250 <= _wc(en) <= 900 and 250 <= _wc(fr) <= 900


_FR_WORDS = re.compile(
    r"\b(des|les|une|vous|nous|sont|pour|dans|avec|mais|être|cette|aux|leur|ses"
    r"|comme|tout|pas|sur|par|au|du|est|qui|que|votre|notre|ainsi|donc)\b", re.I)


def _in_range(t):
    return LEN_LO <= _wc(t) <= LEN_HI


def _bleed_en(en):
    """英文里混入法语（如整句 «C'est…»、«nous»）——出现 ≥2 个法语功能词即判违规。"""
    return len(_FR_WORDS.findall(en or "")) >= 2


def _fit_lang(text, label, passes=8):
    """把单篇长度调到 480–520。

    模型自己数不准，用「自适应目标」迭代：按实际结果与目标的偏差，重算下次该要多少词。
    - 偏短时略微超调（模型对「加词」往往打折扣），偏长时略微压低；
    - 跑飞（不在 250–900）时**反向修正目标**再试（不清空、不浪费轮次）；
    - 卡壳（改完词数没变）时按方向**逐级加大**目标（±60 / ±120 …），逼模型真加/真删。
    """
    lo, hi, mid = LEN_LO, LEN_HI, (LEN_LO + LEN_HI) // 2
    best, best_sc = text, abs(_wc(text) - mid)
    cur, target, stall = text, None, 0
    for _ in range(passes):
        n = _wc(cur)
        if lo <= n <= hi:
            return cur
        if target is None:                    # 方向感知：偏短往上超调，偏长往下压
            over = max(12, abs(n - (lo if n < lo else hi)) // 2)
            target = mid + over if n < lo else mid - over
        target = max(300, min(750, int(target)))
        direction = "增加" if target > n else "减少"
        rule = LENGTH_FIT_ADD if target > n else LENGTH_FIT_CUT
        out = chat(LENGTH_FIT_SYSTEM.format(lang=label, target=target, n=n,
                                            direction=direction,
                                            diff=abs(target - n), rule=rule),
                   cur, max_tokens=4096, temperature=0.2).strip()
        m = _wc(out)
        if m < 250:                           # 跑飞（太短）：反向拉高目标再试
            target, stall = mid + 80, 0
            continue
        if m > 900:                           # 跑飞（太长）：反向压低目标再试
            target, stall = mid - 80, 0
            continue
        if abs(m - mid) < best_sc:
            best, best_sc = out, abs(m - mid)
        if m == n:                            # 卡壳：逐级加大目标，逼它真的加/删
            stall += 1
            target = mid + 60 * stall if n < lo else mid - 60 * stall
        else:
            stall = 0
            target = target * mid / m         # 比例反推，逼近 mid
        cur = out
    return best


def _build_pair(system_prompt, item, attempts=3):
    """生成 EN + FR 两篇，再各自把长度调到 480–520。

    模型不总守规矩（长度跑偏、英文里混法语），所以生成后**校验**：
    - 两篇都在 480–520（`_in_range`）；
    - 英文无法语渗透（`_bleed_en`）；
    - 魁省补充题额外检查编造事实（`risky_facts`）。
    不达标就重试，最多 `attempts` 次，取分数最高的一对。
    """
    strict = item.get("source") == "quebec"
    tries = max(attempts, 5) if strict else attempts
    best, best_sc = ("", ""), -1
    for _ in range(tries):
        en, fr = parse_essays(chat(system_prompt, build_essay_prompt(item), max_tokens=8192))
        if not _valid(en, fr):
            continue
        en, fr = _fit_lang(en, "英文"), _fit_lang(fr, "法语")
        risky = strict and (risky_facts(en) or risky_facts(fr))
        sc = (int(_in_range(en)) + int(_in_range(fr))
              - (2 if _bleed_en(en) else 0) - (4 if risky else 0))
        if sc > best_sc:
            best, best_sc = (en, fr), sc
        if sc == 2:                           # 两篇都达标、无渗透、无编造
            break
    if strict and (risky_facts(best[0]) or risky_facts(best[1])):
        print("  [告警] 范文仍含高风险事实表述，请人工复核")
    return best


def build_essays(item):
    return _build_pair(ESSAY_SYSTEM, item)


def fmt_letters(en, fr, den="", dfr="", fr_first=False):
    lines = ["## ✉️ 范文 · 公开信 Lettre ouverte (C1)", ""]
    lines += _fmt_pair(en, fr, den, dfr, fr_first)
    return "\n".join(lines).rstrip()


def build_letters(item):
    return _build_pair(LETTER_SYSTEM, item)


# ---------------------------------------------------------------------------
# 思源写入
# ---------------------------------------------------------------------------
def siyuan_api(path, payload):
    url = SIYUAN["base_url"] + path
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Token {SIYUAN['token']}",
    })
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def siyuan_create(path, title, markdown):
    return siyuan_api("/api/filetree/createDocWithMd", {
        "notebook": SIYUAN["notebook"],
        "path": path,
        "title": title,
        "markdown": markdown,
    })


def note_date(item):
    """沿用该辩题已有笔记的日期（重跑时不改文件名日期）；没有就用今天。"""
    if item.get("source") == "quebec" and item.get("id"):
        stem = f"quebec_{item['id']}"
    else:
        stem = f"{item.get('source', 'topic')}_{slugify(item.get('title', ''))}"
    matches = sorted(INBOX_DIR.glob(f"*_{stem}.md"))
    return matches[0].name[:10] if matches else datetime.now().strftime("%Y-%m-%d")


def doc_stem(item, date=None):
    src = item.get("source", "topic")
    d = date or datetime.now().strftime("%Y-%m-%d")
    if src == "quebec" and item.get("id"):
        return f"{d}_{src}_{item['id']}"
    return f"{d}_{src}_{slugify(item.get('title', ''))}"


def save_local(item, md, date=None):
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    fname = doc_stem(item, date) + ".md"
    (INBOX_DIR / fname).write_text(md, encoding="utf-8")
    return fname


def save_siyuan(item, md, date=None):
    stem = doc_stem(item, date)
    try:
        r = siyuan_create(f"/{SIYUAN_TREE}/{SIYUAN_INBOX}/{stem}", item.get("title", ""), md)
        return r.get("code") == 0, r.get("msg", "")
    except Exception as e:
        return False, str(e)


# ---------------------------------------------------------------------------
# 处理单个辩题
# ---------------------------------------------------------------------------
def process_item(path, local_only=False):
    item = json.loads(path.read_text(encoding="utf-8"))
    title = item.get("title", "").strip()
    date = note_date(item)
    print(f"[导读] {item.get('source')} / {title or path.stem}")
    if not item.get("pro") and not item.get("con"):
        print("  无论点，跳过。")
        return False

    # 1. 三语导读
    try:
        raw = chat(SYSTEM_PROMPT, build_user_prompt(item), max_tokens=4096)
    except Exception as e:
        print(f"  导读调用失败：{e}")
        print("  请检查 .env 里的 DEEPSEEK_API_KEY 是否已填、网络是否可访问 api.deepseek.com。")
        return False
    guide_md = extract_markdown(raw)
    if not guide_md.strip():
        print("  导读返回为空。")
        return False

    # 2. 翻译：背景 + 正方
    blocks = []
    has_intro = bool(item.get("intro"))
    if has_intro:
        blocks.append(item["intro"][:MAX_INTRO_CHARS])
    for p in item.get("pro", []):
        blocks.append(point_text(p))
    try:
        pro_res = translate_blocks(blocks)
    except Exception as e:
        print(f"  翻译(背景+正方)失败：{e}")
        return False
    if has_intro:
        intro_tr, pro_trs = pro_res[0], pro_res[1:]
    else:
        intro_tr, pro_trs = {}, pro_res

    # 3. 翻译：反方
    con_trs = []
    if item.get("con"):
        try:
            con_trs = translate_blocks([point_text(p) for p in item["con"]])
        except Exception as e:
            print(f"  翻译(反方)失败：{e}")
            return False

    # 4. 范文：议论文（EN + FR）+ 公开信（EN + FR）
    print("  生成范文·议论文（EN + FR）…")
    try:
        essay_en, essay_fr = build_essays(item)
    except Exception as e:
        print(f"  议论文生成失败：{e}")
        essay_en, essay_fr = "", ""
    if not essay_en or not essay_fr:
        print(f"  [告警] 议论文不完整（EN {len(essay_en)} 字符 / FR {len(essay_fr)} 字符）")

    print("  生成范文·公开信（EN + FR）…")
    try:
        letter_en, letter_fr = build_letters(item)
    except Exception as e:
        print(f"  公开信生成失败：{e}")
        letter_en, letter_fr = "", ""
    if not letter_en or not letter_fr:
        print(f"  [告警] 公开信不完整（EN {len(letter_en)} 字符 / FR {len(letter_fr)} 字符）")

    # 5. 范文精讲（结构分析 / 好词好句型 / 重点难点）
    print("  生成范文精讲…")
    try:
        essay_de = build_debrief(essay_en, essay_fr)
        letter_de = build_debrief(letter_en, letter_fr)
    except Exception as e:
        print(f"  精讲生成失败：{e}")
        essay_de = letter_de = ("", "")

    md = build_note(item, guide_md, intro_tr, pro_trs, con_trs,
                    (essay_en, essay_fr, *essay_de),
                    (letter_en, letter_fr, *letter_de))
    fname = save_local(item, md, date)
    print(f"  [本地] 01-Inbox/{fname}")
    if local_only:
        return True
    ok, msg = save_siyuan(item, md, date)
    print(f"  [思源] Debate/01-Inbox {'OK' if ok else 'ERR: ' + msg}")
    return True


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def load_converted():
    if CONVERTED_FILE.exists():
        return set(json.loads(CONVERTED_FILE.read_text(encoding="utf-8")))
    return set()


def save_converted(s):
    CONVERTED_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONVERTED_FILE.write_text(json.dumps(sorted(s), ensure_ascii=False), encoding="utf-8")


def main():
    args = sys.argv[1:]
    local_only = "--local-only" in args
    force = "--force" in args
    paths = [a for a in args if not a.startswith("--")]

    if paths:
        files = [Path(p) for p in paths]
    else:
        files = sorted(DATA_DIR.glob("*/*.json")) if DATA_DIR.exists() else []

    if not files:
        print("没有待处理的辩题。先跑 `python fetch.py` 抓取。")
        return

    if not LLM.get("api_key"):
        print("未配置 DEEPSEEK_API_KEY。请编辑 .env 填入你的 DeepSeek API key 后再运行。")
        return

    converted = load_converted()
    n = 0
    for f in files:
        if str(f) in converted and not force:
            print(f"[跳过] {f}")
            continue
        try:
            if process_item(f, local_only=local_only):
                converted.add(str(f))
                n += 1
        except Exception as e:
            print(f"  [出错] {f}: {e}")
    save_converted(converted)
    print(f"完成：新生成三语导读 {n} 份。")


if __name__ == "__main__":
    main()
