"""把 token 折算成 API 费用：未命中输入、缓存命中、缓存写入、输出，各乘各的单价。

单价是美元 / 100 万 token，2026-12-26 从官方价格页抄录：
  OpenAI     https://developers.openai.com/api/docs/pricing（标准档；缓存写入按 30 分钟档）
  Google     https://ai.google.dev/gemini-api/docs/pricing（付费标准档）
  Anthropic  https://platform.claude.com/docs/en/about-claude/pricing（缓存写入分 5 分钟档和 1 小时档，1 小时档是输入价的 2 倍）
  DeepSeek   https://api-docs.deepseek.com/quick_start/pricing（高峰价）
没有官方单价的模型不猜，页面上单独列出，用户可以自己填。
"""
import math, re
from collections import defaultdict

import accounts as A
from accounts import AccountError as CostError

CHECKED = "2026-12-26"
LONG = 272_000      # OpenAI：单次输入（含缓存）超过它，这次调用全部按长上下文价
LIMITS = {"claude-haiku-5-5": 100_000}
PARTS = ("input", "cached", "write", "output")


def openai(i, c, w, o): return [("", (i, c, w, o), (i * 2, c * 2, w * 2, o * 1.5))]
def flat(i, c, w, o): return [("", (i, c, w, o), None)]
def claude(i, c, o): return flat(i, c, i * 1.25, o)
def limit(name): return LIMITS.get(canonical(name), LONG)


# 模型 → [(从哪天起, 普通价, 长上下文价)]，每组价格是（输入, 缓存命中, 缓存写入, 输出）。没有写入价的，写入按输入价算
PRICES = {
    "gpt-6.3-astra": openai(8, .4, 10, 40), "gpt-6.2-astra": openai(8, .4, 10, 40), "gpt-6-astra": openai(10, 1, 12.5, 50),
    "gpt-6.2-sol": openai(2, .1, 2.5, 10), "gpt-6.1-sol": openai(2, .1, 2.5, 10), "gpt-6-sol": openai(2, .2, 2.5, 10),
    "gpt-6.1-terra": openai(1, .05, 1.25, 5), "gpt-6-luna": openai(.1, .01, .125, .5),
    "gpt-5.6-sol": openai(5, .5, 6.25, 30), "gpt-5.6-terra": openai(2, .2, 2.5, 12), "gpt-5.6-luna": openai(.2, .02, .25, 1.2),
    "gpt-5.5": openai(5, .5, 5, 30), "gpt-5.4": openai(2.5, .25, 2.5, 15), "gpt-5.4-mini": flat(.75, .075, .75, 4.5), "gpt-5.4-nano": flat(.2, .02, .2, 1.25),
    "gemini-4-carbon": flat(4, .2, 4, 20), "gemini-4-neon": flat(3, .15, 3, 15), "gemini-4-hydrogen": flat(1.5, .075, 1.5, 7.5),
    "gemini-3.8-flash": [("", (.75, .075, .75, 3.75), None), ("2027-01-01", (1.5, .15, 1.5, 7.5), None)],
    "claude-fable-5-2": claude(8, .2, 40), "claude-fable-5-1": claude(10, .25, 50), "claude-fable-5": claude(10, 1, 50),
    "claude-opus-5-6": claude(4, .2, 20), "claude-opus-5-5": claude(4, .2, 20), "claude-opus-5": claude(5, .5, 25),
    "claude-opus-4-8": claude(5, .5, 25), "claude-opus-4-7": claude(5, .5, 25), "claude-opus-4-6": claude(5, .5, 25), "claude-opus-4-5": claude(5, .5, 25),
    "claude-sonnet-5-6": claude(2, .1, 10), "claude-sonnet-5-5": claude(2, .1, 10), "claude-sonnet-5": claude(2, .2, 10), "claude-sonnet-4-6": claude(3, .3, 15),
    "claude-haiku-5-5": [("", (.1, .01, .125, .5), (.5, .05, .625, 2.5))], "claude-haiku-4-5": claude(1, .1, 5),
    # 快速模式：输入和输出翻倍，缓存按同样的倍数
    "claude-fable-5-2-fast": claude(16, .4, 80), "claude-opus-5-6-fast": claude(8, .4, 40), "claude-opus-5-5-fast": claude(8, .4, 40), "claude-opus-5-fast": claude(10, 1, 50),
    "deepseek-v4-flash": flat(.3, .006, .3, 1.2),
}

# OpenAI 快速模式：官方是标准价的 2 倍，GPT-5.5 是 2.5 倍
for _name in [m for m in PRICES if m.startswith("gpt-")]:
    _by = 2.5 if _name == "gpt-5.5" else 2
    PRICES[_name + "-fast"] = [(d, tuple(p * _by for p in a), b and tuple(p * _by for p in b)) for d, a, b in PRICES[_name]]

ALIAS = {"gemini-3.8-flash-n": "gemini-3.8-flash", "gemini-carbon": "gemini-4-carbon", "gemini-neon": "gemini-4-neon", "gemini-hydrogen": "gemini-4-hydrogen"}


def canonical(name):
    """Antigravity 有时记显示名，有时记内部名，合成一个：Claude Opus 4.6 (Thinking) → claude-opus-4-6"""
    m = re.sub(r"\s+", "-", re.sub(r"\s*\([^)]*\)", "", name).strip().lower())
    if m.startswith("claude-"):
        m = re.sub(r"\[1m\]|-thinking$|-20\d{6}(?=$|-fast$)", "", m).replace(".", "-")
    return ALIAS.get(m, m) or "未知"


# ---------- 自己填的单价 ----------
def custom_file(): return A.STORE / "prices.json"


def valid(p):
    return isinstance(p, list) and len(p) == 4 and all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and 0 <= x <= 10000 for x in p)


def custom():
    if A.read(custom_file()) is None:
        return {}
    d = A.load_json(custom_file(), None)
    if not isinstance(d, dict) or not all(valid(v) for v in d.values()):
        raise CostError("读不懂你填的单价，没有改动")
    return d


def set_price(model, price):
    """price 为空表示恢复官方价。"""
    if not isinstance(model, str) or not 0 < len(model) <= 100:
        raise CostError("不认识这个模型")
    if price is not None and not valid(price):
        raise CostError("单价要填 0 到 10000 之间的数字")
    A.folder()
    try:
        with A.locked(A.STORE / "prices.lock"):
            d = custom()
            d.pop(model, None)
            if price is not None:
                d[model] = price
            if len(d) > 300:
                raise CostError("自己填的单价太多了")
            A.save_json(custom_file(), d)
    except OSError as e:
        raise CostError("保存失败，单价没有改动") from e
    return {}


def price_of(model, day, long, own, extra={}):
    """（单价, 是不是按长上下文价）。自己填的价没有长上下文加价。"""
    if model in own:
        return own[model], False
    rows = [r for r in PRICES.get(model, []) if r[0] <= day]
    if not rows:
        return extra.get(model), False
    _, normal, more = rows[-1]
    return (more, True) if long and more else (normal, False)


# ---------- 汇总 ----------
def report(rows, days, own, extra={}):
    """extra：没有官方单价时用的单价。rows：[(应用, 日期, 模型, 是不是超长, 项目, [输入, 缓存命中, 缓存写入, 输出, 次数, 写入里 1 小时档的])]，输入包含命中和写入。
    最后一项可以没有，后面还可以带当时记下的费用；1 小时档按输入价的 2 倍算，用户自己填的单价除外。"""
    blank = lambda: {"cost": 0.0, "parts": [0.0] * 4, "tokens": [0] * 4, "requests": 0, "saved": 0.0, "long": 0, "extra": 0.0, "hour": 0}
    total, models = blank(), defaultdict(blank)
    daily, projects = {d: {"cost": 0.0, "tokens": 0, "requests": 0, "input": 0, "cached": 0} for d in days}, defaultdict(lambda: {"cost": 0.0, "tokens": 0, "requests": 0, "input": 0, "cached": 0})
    for app, day, name, long, project, (inp, hit, write, out, n, *rest) in rows:
        if day not in daily:
            continue
        hit = min(hit, inp)
        write = min(write, inp - hit)
        model, tokens = canonical(name), [inp - hit - write, hit, write, out]
        price, is_long = price_of(model, day, long, own, extra)
        hour = min(rest[0], write) if rest else 0
        # 1 小时档比 5 分钟档贵出来的部分，加在写入费用上
        more = lambda p: 0 if model in own else hour * (p[0] * 2 - p[2]) / 1e6
        m = models[app, model]
        for x in (daily[day], projects[project or "没有记录项目"]):
            x["tokens"] += inp + out
            x["requests"] += n
            x["input"] += inp
            x["cached"] += hit
        for x in (m, total):
            x["tokens"] = [a + b for a, b in zip(x["tokens"], tokens)]
            x["requests"] += n
            x["hour"] += hour
        if price is None:
            continue
        parts = [t * p / 1e6 for t, p in zip(tokens, price)]
        parts[2] += more(price)
        # CC Switch 记下了当时的费用：单价后来变过，以当时的为准
        paid = rest[1] if len(rest) > 1 and model not in own else 0
        if paid and sum(parts):
            parts = [p * paid / sum(parts) for p in parts]
        cost, normal = sum(parts), price_of(model, day, False, own, extra)[0]
        above = cost - sum(t * p / 1e6 for t, p in zip(tokens, normal)) - more(normal) if is_long else 0
        # 和完全不用缓存相比省了多少；写缓存比普通输入贵的部分要扣掉
        saved = (hit * (price[0] - price[1]) - write * (price[2] - price[0])) / 1e6 - more(price)
        for x in (m, total):
            x["parts"] = [a + b for a, b in zip(x["parts"], parts)]
            x["cost"] += cost
            x["saved"] += saved
            x["extra"] += above
            x["long"] += n if is_long else 0
        daily[day]["cost"] += cost
        projects[project or "没有记录项目"]["cost"] += cost
    last = max(days, default="")
    out = []
    for (app, model), m in models.items():
        price = price_of(model, last, False, own, extra)[0]
        higher = price_of(model, last, True, own, extra)
        out.append({"app": app, "model": model, **m, "price": price, "longPrice": higher[0] if higher[1] else None, "hourPrice": price[0] * 2 if price and m["hour"] and model not in own else None, "custom": model in own, "official": model in PRICES})
    out.sort(key=lambda m: (m["price"] is None, -m["cost"], -sum(m["tokens"])))
    return {"total": total, "days": [{"day": d, **v} for d, v in daily.items()], "models": out,
            "projects": sorted(({"name": k, **v} for k, v in projects.items()), key=lambda x: (-x["cost"], -x["tokens"])), "checked": CHECKED}
