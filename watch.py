"""菜单栏用的额度汇总和提醒：只读额度，只写自己的提醒记录。

Codex 的额度来自本机会话记录，随时可读；Antigravity 要启动一次 agy，所以 10 分钟才查一次。
同一个额度周期里，快用完和用完各提醒一次；提醒过的额度恢复时，再提醒一次。
两个 Codex 窗口都看；换下来的账号恢复了也会说一声。
"""
import threading, time
from datetime import datetime

import accounts as A
import antigravity as G

NEAR, FULL = 80, 100
KEEP, RETRY = 600, 300
LOW = 50                # 同一个周期里，数字小幅回落不算恢复
LATE = 12 * 3600        # 恢复很久才发现（比如电脑关着），就不提醒了
_lock, _failed = threading.Lock(), {}


def sent_file(): return A.STORE / "alerts.json"


def antigravity(fresh=False):
    """查不到或没登录时，过 5 分钟再试，不要每分钟都启动 agy。"""
    if not fresh and _failed and time.time() - _failed["t"] < RETRY:
        return _failed["data"]
    try:
        d = G.account(fresh, KEEP)
    except A.AccountError as e:
        d = {"error": str(e)}
    _failed.clear()
    if d.get("error") or not d.get("signedIn"):
        _failed.update(t=time.time(), data=d)
    return d


def row(app, name, d, limits, note, id=None, bar=True):
    """id 区分同一个应用的两个窗口；bar 是要不要在菜单栏上占一格。"""
    base = {"id": id or app, "app": app, "name": name, "bar": bar}
    if d.get("error") or not d.get("signedIn"):
        return {**base, "email": "", "limits": [], "used": None, "note": d.get("error") or "没有登录"}
    out = [{"group": g, "label": x["label"], "used": x["used"], "resets": x["resets"], "until": x.get("until"), "elapsed": x.get("elapsed"), "hint": x.get("hint") or ""}
           for g, x in limits if x.get("used") is not None]
    return {**base, "email": d.get("email") or "", "limits": out,
            "used": max((x["used"] for x in out), default=None), "note": note if out else "还没有额度记录"}


def overview(codex, window=lambda: None, fresh=False):
    c, g = codex(), antigravity(fresh)
    try:
        w = window()
    except A.AccountError:
        w = None
    mine = lambda d: ([("", x) for x in d.get("limits") or []], f"更新于 {d.get('limitsAt', '')[5:]}")
    second = [row("codex", "Codex " + w["name"], {"signedIn": True, "email": w["account"]["email"], **w}, *mine(w), id="codex2", bar=bool(w["running"]))] if w and w["account"] else []
    return {"apps": [row("codex", "Codex", c, *mine(c)), *second,
                     row("antigravity", "Antigravity", g, [(x["name"], y) for x in g.get("groups") or [] for y in x["limits"]], f"查询于 {g.get('at', '')}")]}


def same_window(a, b):
    """重置时间可能差一两分钟，相差半小时以内算同一个窗口。"""
    try:
        x, y = (datetime.strptime("2000-" + t, "%Y-%m-%d %H:%M") for t in (a, b))
    except ValueError:
        return a == b
    gap = abs((x - y).total_seconds())
    return min(gap, 366 * 86400 - gap) < 1800


def spare(saved):
    """上次记录里剩得最多的另一个 Codex 账号。"""
    ok = [(max(x["used"] for x in a["limits"]), a["email"]) for a in saved
          if a.get("limits") and not a.get("broken") and all(x.get("used") is not None for x in a["limits"])]
    used, email = min(ok, default=(FULL, ""))
    return f"{email} 上次记录还剩 {100 - round(used)}%，可以换过去。" if used < NEAR else ""


def alerts(data, saved=()):
    """返回这次要弹出的提醒，并记下来，免得重复。"""
    with _lock:
        old = A.load_json(sent_file(), {})
        old = {k: v for k, v in old.items() if isinstance(v, dict) and k.count("|") == 3} if isinstance(old, dict) else {}
        now, new, out, seen = time.time(), {}, [], set()
        for a in data["apps"]:
            full = {x["group"] for x in a["limits"] if x["used"] >= FULL}
            for x in a["limits"]:
                key = "|".join((a["app"], a["email"], x["group"], x["label"]))
                was, what = old.get(key), f"{x['group']} {x['label']}额度".strip()
                same = bool(was) and same_window(was.get("resets", ""), x["resets"])
                level = FULL if x["used"] >= FULL else NEAR if x["used"] >= NEAR else 0
                seen.add(key)
                if level:
                    sent = was["level"] if same else 0
                    new[key] = {"level": max(level, sent), "resets": x["resets"], "until": x.get("until")}
                    if level > sent:
                        body = f"{what}已用 {int(x['used'])}%" + (f"，{x['resets']} 重置。" if x["resets"] else "。") + (f"{x['hint']}。" if x.get("hint") else "")
                        out.append({"id": f"{key}|{level}", "app": a["app"], "title": f"{a['name']} 额度{'用完了' if level == FULL else '快用完了'}",
                                    "body": body + (spare(saved) if a["app"] == "codex" else "")})
                elif was and same and x["used"] >= LOW:
                    new[key] = was
                elif was and x["group"] not in full and now - (was.get("until") or now) < LATE:
                    out.append({"id": f"{key}|0", "app": a["app"], "title": f"{a['name']} 额度恢复了", "body": f"{what}已经重置，可以继续用。"})
        have = {a["email"] for a in saved if not a.get("broken")}
        for key, was in old.items():
            app, email, group, label = key.split("|")
            if key in seen:
                continue
            if any(a["app"] == app and not a["limits"] and a["email"] in ("", email) for a in data["apps"]):
                new[key] = was      # 这次没查到，保留原来的记录
            elif app == "codex" and email in have and was.get("until"):
                # 已经换下来的账号：到了重置时间，而且另一份额度没有用完，就说一声
                if was["until"] > now:
                    new[key] = was
                elif now - was["until"] < LATE and not any(k.startswith(f"{app}|{email}|{group}|") and v["level"] >= FULL and (v.get("until") or 0) > now for k, v in old.items()):
                    out.append({"id": f"{key}|0", "app": app, "title": f"{email} 的额度恢复了", "body": f"{label}额度已经重置，可以换回去用。"})
        if new != old:
            A.folder()
            A.save_json(sent_file(), new)
        return out
