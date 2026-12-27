"""用量统计：把所有 AI 的每一次调用放在一起，算出费用、token、缓存命中、速度和首字。页面布局参考 CC Switch（MIT）。只读。"""
from datetime import datetime, timedelta
from statistics import median

import antigravity_usage as W
import ccswitch as X
import claude_usage as K
import costs as C
import sessions as S
import speed as P

PAGE = 50
MAKERS = (("claude", "Anthropic"), ("gpt", "OpenAI"), ("codex", "OpenAI"), ("gemini", "Google"), ("deepseek", "DeepSeek"), ("grok", "xAI"), ("kimi", "Moonshot"), ("minimax", "MiniMax"), ("glm", "智谱"), ("qwen", "阿里"))


def maker(model): return next((name for key, name in MAKERS if C.canonical(model).startswith(key)), "其他")


def gather(files, start):
    """每次调用一条：at、app、provider、model、input（含缓存）、cached、write、hour、output、wait、spent、project。"""
    codex, bad = P.codex(files, start)
    namer, names = S.project_namer(), {}
    out = []
    for c in codex:
        key = c["session"]
        if key not in names:
            names[key] = namer(*key)[0]
        custom = c["provider"] not in ("", "openai") and c["provider"]
        out.append({**c, "app": "codex", "provider": custom or maker(c["model"]), "project": names[key]})
    claude, failed, since = K.calls(start)
    out += [{**c, "app": "claude", "provider": maker(c["model"])} for c in claude]
    agy, worse = W.collect(start)
    out += [{**c, "app": "antigravity", "provider": "Google"} for c in agy]
    other, old, prices, worst = X.collect(start)
    out += [{**c, "provider": maker(c["model"])} for c in other]
    return out, [{**c, "provider": maker(c["model"])} for c in old], prices, bad + failed + worse + worst, since


def row(c, bucket):
    long = c.get("long", c["input"] > C.limit(c["model"]))
    return (c["app"], bucket, c["model"], long, c.get("project", ""), [c["input"], c["cached"], c.get("write", 0), c["output"], c.get("n", 1), c.get("hour", 0), c.get("paid", 0)])


def pace(calls):
    fit = [c for c in calls if P.rate(c["app"], c)]
    waits = [c["wait"] for c in calls if c.get("wait")]
    return {"speed": sum(c["output"] for c in fit) / sum(c["spent"] for c in fit) if fit else None, "wait": median(waits) if waits else None}


def groups(items, key):
    out = {}
    for c in items:
        out.setdefault(key(c), []).append(c)
    return out


def report(files, span="1", app="all", provider="", model="", page=0, now=None):
    """span：1 今天，0 昨天，其余是最近几天。"""
    now = now or datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    n = max(0, min(int(span), 365))
    first = today - timedelta(days=1 if n == 0 else n - 1)
    end = today if n == 0 else now + timedelta(days=1)
    hourly = n < 2
    shape = "%Y-%m-%d %H" if hourly else "%Y-%m-%d"
    buckets = [(first + timedelta(hours=h)).strftime(shape) for h in range(24 if n == 0 else now.hour + 1)] if hourly else [(first + timedelta(days=i)).strftime(shape) for i in range(n)]
    calls, old, prices, failed, since = gather(files, first.timestamp())
    calls = [c for c in calls if c["at"] < end.timestamp()]
    old = [] if hourly else old     # 只剩每天合计的旧记录，分不出小时
    for c in calls:
        c["bucket"] = datetime.fromtimestamp(c["at"]).strftime(shape)
    everything = calls + [{**c, "bucket": c["day"]} for c in old]
    apps = {k: sum(c.get("n", 1) for c in v) for k, v in groups(everything, lambda c: c["app"]).items()}
    name = lambda c: C.canonical(c["model"])
    chosen = [c for c in everything if app in ("all", c["app"])]
    options = {k: sorted({name(c) for c in v}) for k, v in sorted(groups(chosen, lambda c: c["provider"]).items())}
    chosen = [c for c in chosen if provider in ("", c["provider"]) and model in ("", name(c))]
    own = C.custom()
    count = lambda items: C.report([row(c, c["bucket"]) for c in items], buckets, own, prices)
    out = count(chosen)
    paces = {k: pace(v) for k, v in groups(chosen, lambda c: (c["app"], name(c))).items()}
    for m in out["models"]:
        m.update(paces[m["app"], m["model"]])
    providers = []
    for k, v in groups(chosen, lambda c: c["provider"]).items():
        providers.append({"name": k, "apps": sorted({c["app"] for c in v}), **count(v)["total"], **pace(v)})
    windows = []
    if S.extra():   # 另开过窗口才需要分开看；只有 Codex 能分
        for k, v in groups([c for c in chosen if c["app"] == "codex"], lambda c: c.get("window") or "主窗口").items():
            windows.append({"name": k, "apps": ["codex"], **count(v)["total"], **pace(v)})
    single = sorted((c for c in chosen if "at" in c), key=lambda c: -c["at"])
    page = max(0, min(int(page), max(0, len(single) - 1) // PAGE))
    logs = []
    for c in single[page * PAGE:(page + 1) * PAGE]:
        one = count([c])
        m = one["models"][0]
        logs.append({"at": c["at"], "app": c["app"], "model": m["model"], "provider": c["provider"], "project": c.get("project", ""), "window": c.get("window", ""), "tokens": m["tokens"], "cost": m["cost"], "priced": m["price"] is not None,
                     "long": m["long"], "speed": P.rate(c["app"], c), "wait": c.get("wait")})
    return {**out, "hourly": hourly, "apps": apps, "options": options, "providers": sorted(providers, key=lambda p: -p["cost"]), "windows": windows, "logs": logs, "logCount": len(single), "page": page, "pages": max(1, -(-len(single) // PAGE)),
            "merged": sum(c["n"] for c in chosen if "n" in c), "failed": failed, "claudeSince": since if since and since > first.strftime("%Y-%m-%d") else None, "now": now.strftime("%H:%M:%S")}
