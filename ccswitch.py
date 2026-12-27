"""其他 AI 的用量：只读 CC Switch 在本机的统计库（没装 CC Switch 就没有）。

Codex、Claude Code 和 Antigravity 由工具箱自己读原始记录，这里跳过，免得算两次。
"""
import sqlite3
from datetime import datetime
from urllib.parse import quote

import accounts as A
import costs as C

OWN = ("codex", "claude", "agy")
# Claude 桌面版和 CC Switch 一样，归在 Claude 名下
SAME = {"claude-desktop": "claude"}


def collect(start):
    """（逐次调用, 只剩每天合计的旧记录, 单价, 没读出来的数量）。旧记录会被 CC Switch 合并成每天一行。"""
    path = A.HOME / ".cc-switch/cc-switch.db"
    if not path.exists():
        return [], [], {}, 0
    marks = ",".join("?" * len(OWN))
    # input_token_semantics = 1 表示输入已经包含缓存，其余的要自己加上
    whole = "input_tokens + CASE input_token_semantics WHEN 1 THEN 0 ELSE cache_read_tokens + cache_creation_tokens END, cache_read_tokens, cache_creation_tokens, output_tokens"
    try:
        db = sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True, timeout=2)
        try:
            logs = db.execute(f"SELECT created_at, app_type, model, {whole}, first_token_ms, COALESCE(duration_ms, latency_ms), total_cost_usd FROM proxy_request_logs WHERE created_at >= ? AND app_type NOT IN ({marks})", (start, *OWN)).fetchall()
            old = db.execute(f"SELECT date, app_type, model, {whole}, request_count, total_cost_usd FROM usage_daily_rollups WHERE date >= ? AND app_type NOT IN ({marks})", (datetime.fromtimestamp(start).strftime("%Y-%m-%d"), *OWN)).fetchall()
            prices = db.execute("SELECT model_id, input_cost_per_million, cache_read_cost_per_million, cache_creation_cost_per_million, output_cost_per_million FROM model_pricing").fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return [], [], {}, 1
    calls = []
    for at, app, model, inp, hit, write, out, first, whole_ms, cost in logs:
        timed = first and whole_ms and whole_ms > first
        calls.append({"at": at, "app": SAME.get(app, app), "model": model, "input": inp, "cached": hit, "write": write, "output": out, "paid": float(cost or 0),
                      "wait": first / 1000 if timed else None, "spent": (whole_ms - first) / 1000 if timed else None})
    days = [{"day": day, "app": SAME.get(app, app), "model": model, "input": inp, "cached": hit, "write": write, "output": out, "n": n, "paid": float(cost or 0), "wait": None, "spent": None} for day, app, model, inp, hit, write, out, n, cost in old]
    extra = {}
    for name, *price in prices:
        try:
            extra[C.canonical(name)] = tuple(map(float, price))
        except ValueError:
            continue
    return calls, days, extra, 0
