"""输出速度和首字时间：只读本机记录，不读聊天内容。思路参考 CC Switch（MIT）。

首字 = 发出请求到模型开始输出；速度 = 输出 token ÷ 生成时间（不含等首字的时间）。
Antigravity 直接记录了这两个时间。Codex 没有逐次记录，按日志里的时刻推算，所以是约数。
"""
import json, os, threading
from datetime import datetime, timedelta
from statistics import median

import antigravity_usage as W
import costs as C
import sessions as S

# 太短的回复算出来的速度不可靠，不计入；推算的要求更高
MIN_OUTPUT = {"antigravity": 100}   # 其余 200
FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens")
WRITE = "cache_write_input_tokens"
WANTED = (b'"token_count"', b'"token_usage_record"', b'"turn_context"', b'"response_item"', b'"item_completed"', b'"task_started"', b'"turn_aborted"', b'"thread_settings_applied"')
_lock, _cache = threading.Lock(), {}


def seconds(ts): return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def codex_file(path):
    """一个会话文件里的每次调用。用量的算法和 server.scan_usage 相同。"""
    out, model, prev, meta, fast = [], "未知", None, {}, False
    ready = start = first = timing = None  # 最近一次可以发请求的时刻、这次请求的起点、开始输出的时刻、算好的计时
    for i, line in enumerate(S.stream(path)):
        head = line[:400]
        if i and not any(w in head for w in WANTED):
            continue
        try:
            d = json.loads(line)
            p, kind, at = d.get("payload") or {}, d.get("type"), seconds(d["timestamp"])
        except (ValueError, KeyError, AttributeError):
            continue
        what = p.get("type") or ""
        if i == 0:
            meta = p
        elif kind == "turn_context":
            model, ready = p.get("model") or model, at
        elif kind == "response_item":
            if what == "reasoning" or what.endswith("_call") or what == "message" and p.get("role") == "assistant":
                start = start or ready
            elif what == "message" or what.endswith("_output"):
                ready = at
        elif what == "thread_settings_applied":
            fast = (p.get("thread_settings") or {}).get("service_tier") in ("priority", "fast")
        elif what in ("task_started", "turn_aborted"):
            ready, start, first, timing = at, None, None, None
        elif what == "item_completed":
            if (p.get("item") or {}).get("type") in ("Reasoning", "AgentMessage") and p.get("started_at_ms"):
                first = min(first or 1e12, p["started_at_ms"] / 1000)
        elif kind == "token_usage_record":
            begin, made = start or ready, (p.get("usage") or {}).get("output_tokens")
            timing = (made, first - begin, at - first) if begin and first and begin < first <= at else None
            start = first = None
        elif what == "token_count":
            info = p.get("info") or {}
            total, last = info.get("total_token_usage"), info.get("last_token_usage")
            if not total:
                continue
            same = prev and all(total.get(k, 0) >= prev.get(k, 0) for k in FIELDS)
            use = [total.get(k, 0) - (prev.get(k, 0) if same else 0) for k in FIELDS] if same or not last else [last.get(k, 0) for k in FIELDS]
            write = max(0, total.get(WRITE, 0) - prev.get(WRITE, 0) if same else (last or total).get(WRITE, 0))
            prev, done, timing = total, timing, None
            # 从父会话复制来的历史不重复计算
            if d.get("ordinal", i) < (meta.get("subagent_history_start_ordinal") or 0) or d["timestamp"] < (meta.get("timestamp") or "") or not any(use):
                continue
            wait, spent = done[1:] if done and done[0] == use[2] else (None, None)
            out.append({"at": at, "model": model + "-fast" if fast else model, "input": use[0], "cached": use[1], "write": write, "output": use[2], "wait": wait, "spent": spent,
                        "long": (last or {}).get("input_tokens", use[0]) > C.LONG, "provider": meta.get("model_provider") or "", "session": (meta.get("id"), meta.get("cwd") or "")})
    return out


def codex(files, start):
    """只重读变过的文件。"""
    out, failed, window = [], 0, S.window_finder()
    with _lock:
        for f in files:
            try:
                s = os.stat(f)
                if s.st_mtime < start:
                    continue
                key = (s.st_size, s.st_mtime_ns)
                if _cache.get(f, (None,))[0] != key:
                    _cache[f] = key, codex_file(f)
            except Exception:  # 单个文件坏了不影响整体，但要在页面上报出来
                failed += 1
                continue
            name = window(f)
            out += [{**c, "window": name} if name else c for c in _cache[f][1] if c["at"] >= start]
    return out, failed


def rate(app, c):
    ok = c["spent"] and c["spent"] >= 0.1 and c["output"] >= MIN_OUTPUT.get(app, 200) and c["output"] / c["spent"] <= 10000
    return c["output"] / c["spent"] if ok else None


def summary(app, calls):
    fit = [c for c in calls if rate(app, c)]
    waits = [c["wait"] for c in calls if c["wait"]]
    total = {k: sum(c[k] for c in calls) for k in ("input", "cached", "output")}
    return {"app": app, "requests": len(calls), **total, "speed": sum(c["output"] for c in fit) / sum(c["spent"] for c in fit) if fit else None,
            "samples": len(fit), "wait": median(waits) if waits else None, "last": max((c["at"] for c in calls), default=None)}


def report(files, days=1):
    start = (datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)).timestamp()
    data = {"codex": codex(files, start), "antigravity": W.collect(start)}
    models = {}
    for app, (calls, _) in data.items():
        for c in calls:
            models.setdefault((app, c["model"]), []).append(c)
    recent = sorted(({**c, "app": app, "speed": rate(app, c)} for app, (calls, _) in data.items() for c in calls), key=lambda c: -c["at"])[:30]
    return {"apps": [summary(app, calls) for app, (calls, _) in data.items()], "failed": sum(f for _, f in data.values()), "recent": recent,
            "models": sorted(({**summary(app, calls), "model": m} for (app, m), calls in models.items()), key=lambda m: -m["requests"]), "now": datetime.now().strftime("%H:%M:%S")}
