#!/usr/bin/env python3
"""Wrangler Deck：管理 Codex 和 Antigravity，只在本机提供页面。

安全约定：只监听 127.0.0.1；登录令牌不发给页面；
只会改动两个 Codex 文件，而且都要用户点击：
auth.json（换号，accounts.py）和 config.toml 里的开关（tools.py）。
另开的窗口用自己的文件夹 ~/.codex-2（windows.py），不动 ~/.codex。
Antigravity 只会改动钥匙串里的登录和两处跟着账号走的小记录（antigravity_accounts.py）。
"""
import collections, glob, json, os, re, sys, threading, time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import accounts as A
import antigravity as G
import antigravity_accounts as X
import antigravity_tools as Y
import antigravity_usage as W
import costs as C
import apps as P
import stats as U
import speed as V
try:
    import network as N        # 可选的“网络”页。没有 network.py 和 web/network.js 时，这一页不出现，换号前也不把关
except ModuleNotFoundError:
    N = SimpleNamespace(guard=lambda: None, info=lambda: {"gate": False})
import prompts as M
import schemes as Z
import search as Q
import sessions as S
import steps as D
import pace as J
import checkup as K
import watch as H
import tools as T
import windows as E

ROOT = Path(__file__).resolve().parent
WEB, CACHE = ROOT / "web", Path(os.environ.get("TOOLBOX_CACHE") or ROOT / ".cache") / "usage.json"
PORT = int(os.environ.get("PORT", "4517"))
CODEX = S.CODEX
S.extra = A.windows
FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens")


def rollouts():
    return [f for _, home in S.homes() for d in ("sessions", "archived_sessions")
            for f in glob.glob(os.path.join(home, d, "**", "rollout-*"), recursive=True)
            if f.endswith((".jsonl", ".jsonl.zst"))]


# ---------- 用量 ----------
def scan_usage(path):
    """逐文件统计：按 (本地日期, 模型) 汇总。用累计值做差，避免重复事件算两次。"""
    days, model, prev, limits, meta, points, seen = {}, "未知", None, None, {}, [], {}
    for i, line in enumerate(S.stream(path)):
        head = line[:400]
        if i and b'"token_count"' not in head and b'"turn_context"' not in head:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        p = d.get("payload") or {}
        if i == 0:
            meta = p
            continue
        if d.get("type") == "turn_context":
            model = p.get("model") or model
            continue
        if p.get("type") != "token_count":
            continue
        ts = d.get("timestamp") or ""
        both = [w for w in map((p.get("rate_limits") or {}).get, ("primary", "secondary")) if w]
        if both:        # 有时会记一条空的，不算
            limits = {"at": ts, **p["rate_limits"]}
            for w in both:      # 只记变化，用来算用得多快
                m, now = w.get("window_minutes") or 0, (w.get("used_percent"), round((w.get("resets_at") or 0) / J.SAME))
                if now[0] is not None and now[1] and seen.get(m) != now:
                    seen[m] = now
                    points.append([ts, m, now[0], w["resets_at"]])
        info = p.get("info") or {}
        total, last = info.get("total_token_usage"), info.get("last_token_usage")
        if not total:
            continue
        # 从父会话复制来的历史不重复计算
        if d.get("ordinal", i) < (meta.get("subagent_history_start_ordinal") or 0) or ts < (meta.get("timestamp") or ""):
            prev = total
            continue
        if prev and all(total.get(k, 0) >= prev.get(k, 0) for k in FIELDS):
            use = [total.get(k, 0) - prev.get(k, 0) for k in FIELDS]
        else:
            use = [(last or total).get(k, 0) for k in FIELDS]
        prev = total
        if not any(use):
            continue
        row = days.setdefault(S.local(ts)[:10] + "|" + model, [0, 0, 0, 0])
        for n, v in enumerate(use):
            row[n] += v
        row[3] += 1
    return {"id": meta.get("id"), "cwd": meta.get("cwd") or "", "days": days, "limits": limits, "points": points}


def safe_scan(path):
    try:
        return scan_usage(path)
    except Exception as e:  # 单个文件坏了不影响整体，但要在页面上报出来
        return {"error": type(e).__name__}


_lock = threading.Lock()


def usage_files():
    with _lock:
        try:
            cache = json.loads(CACHE.read_text("utf-8"))
        except (OSError, ValueError):
            cache = {}
        files = {f: "v3:%d:%d" % (os.stat(f).st_size, os.stat(f).st_mtime) for f in rollouts()}
        todo = [f for f, k in files.items() if cache.get(f, {}).get("key") != k]
        if todo:
            # 大文件先处理，避免最后只剩一个进程在跑
            todo.sort(key=lambda f: -os.path.getsize(f))
            with ProcessPoolExecutor(4, initializer=Q.quit_with_parent) as ex:
                for f, r in zip(todo, ex.map(safe_scan, todo)):
                    cache[f] = {"key": files[f], **r}
        cache = {f: cache[f] for f in files}
        if todo:
            CACHE.parent.mkdir(mode=0o700, exist_ok=True)
            S.write(CACHE, json.dumps(cache, ensure_ascii=False).encode())
        return cache


def api_usage(q):
    n = max(1, min(int(q.get("days", ["7"])[0]), 90))
    today = datetime.now().date()
    keys = [(today - timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]
    daily = {k: [0, 0, 0, 0] for k in keys}
    models, projects = collections.Counter(), collections.Counter()
    namer, window, failed = S.project_namer(), S.window_finder(), 0
    windows = {n: [0, 0, 0, 0] for n, _ in S.homes()}
    for f, r in usage_files().items():
        w = window(f)
        failed += "error" in r
        for key, v in (r.get("days") or {}).items():
            day, model = key.split("|", 1)
            if day in daily:
                daily[day] = [a + b for a, b in zip(daily[day], v)]
                windows[w] = [a + b for a, b in zip(windows.get(w, [0] * 4), v)]
                models[model] += v[0] + v[2]
                projects[namer(r["id"], r["cwd"])[0]] += v[0] + v[2]
    tot = [sum(x) for x in zip(*daily.values())]
    return {"days": [{"day": k, "input": v[0], "cached": v[1], "output": v[2], "requests": v[3]} for k, v in daily.items()],
            "total": dict(zip(("input", "cached", "output", "requests"), tot)),
            "windows": [[n or "主窗口", v[0] + v[2]] for n, v in windows.items()] if len(windows) > 1 else [], "models": models.most_common(6), "projects": projects.most_common(6), "failed": failed}


def api_stats(q):
    get = lambda k, d="": q.get(k, [d])[0]
    return U.report(rollouts(), get("span", "1"), get("app", "all"), get("provider"), get("model"), get("page", "0"))


def latest_limits(since=None, name=""):
    """会话记录里没写是哪个账号，所以换号后只认换号之后的额度。name 是哪个窗口，主窗口是空字。"""
    window = S.window_finder()
    rows = [r["limits"] for f, r in usage_files().items() if r.get("limits") and window(f) == name]
    return max((x for x in rows if not since or x["at"] > since), key=lambda x: x["at"], default=None)


def limit_points(since=None, name=""):
    """这个窗口的额度变化：{周期分钟数: [(时间, 已用, 重置时间)]}。"""
    window, out = S.window_finder(), {}
    for f, r in usage_files().items():
        if r.get("points") and window(f) == name:
            for ts, m, used, reset in r["points"]:
                if not since or ts > since:
                    out.setdefault(m, []).append((datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp(), used, reset))
    return out


def live_limits(since, name=""):
    """正在用的账号：额度，加上照现在的速度几点用完。"""
    last = latest_limits(since, name)
    return show_limits(last, limit_points(since, name)) if last else {}


def show_limits(last, points=None):
    if not last:
        return {}
    now, wins = time.time(), []
    for k in ("primary", "secondary"):
        w = last.get(k)
        if w:
            m, reset = w.get("window_minutes") or 0, w.get("resets_at") or 0
            mine, over = (points or {}).get(m) or [], bool(reset and reset < now)
            used = 0 if over else J.highest(mine, w.get("used_percent"), reset)
            pace = points is not None and J.forecast(mine, used, reset, m, now) or {}
            wins.append({"label": "%d 小时" % (m // 60) if m < 1440 else "%d 天" % (m // 1440), "used": used, "expired": over,
                         "resets": datetime.fromtimestamp(reset).strftime("%m-%d %H:%M") if reset else "", "until": reset,
                         "elapsed": pace.get("elapsed"), "soon": bool(pace.get("out")), "hint": J.words(pace.get("out"), m)})
    return {"limits": wins, "limitsAt": S.local(last["at"])}


def api_account(q):
    o = A.overview()
    who = o["current"]
    if not who:
        return {"signedIn": False}
    return {"signedIn": True, **who, **live_limits(o["since"])}


def api_accounts(q):
    o = A.overview()
    for a in o["saved"]:
        a.update(show_limits(a.pop("limits", None)))
    return {"current": api_account(q), "saved": o["saved"], "previous": o["previous"], "managers": A.managers(), "network": N.info(),
            "running": A.running(), "window": api_window()}


def api_window():
    w = E.overview()
    return w and {**w, **(live_limits(w["since"], w["name"]) if w["account"] else {})}


def api_account_status(q):
    return {"running": A.running(), "login": A.login_status(), "step": P.steps.get("codex"),
            "windows": [n for n, home in A.windows() if A.running(home)]}


def codex_app():
    app = next((a for a in A.APPS if os.path.isdir(a)), None)
    if not app:
        raise A.AccountError("没有找到 ChatGPT 应用")
    return app


def codex_change(change):
    app = codex_app()
    return P.restart_around("codex", app, Path(app).stem, A.running, change, N.guard, (A.STORE / "pending.json").exists)


def post_switch(d):
    limits = latest_limits(A.overview()["since"])
    if not A.profile(d.get("id")).exists():
        raise A.AccountError("没有保存这个账号的登录信息")
    return codex_change(lambda: A.switch(d.get("id"), limits))


def post_undo(d):
    limits = latest_limits(A.overview()["since"])
    if not A.state().get("previous"):
        raise A.AccountError("还没有可以退回的账号")
    return codex_change(lambda: A.undo(limits))


def ag_switch(aid, check=None):
    return P.restart_around("antigravity", X.APP, "Antigravity", X.running, lambda: X.switch(aid), check or (lambda: X.precheck(aid)), X.pending().exists)


def ag_undo(d):
    prev = X.state().get("previous")
    if not prev:
        raise A.AccountError("还没有可以退回的账号")
    return ag_switch(prev, X.check_idle)  # 退回时不检查账号能不能用，免得断网时退不回来


def post_open(d):
    N.guard()
    P.open_app(codex_app())


def window_open(d):
    N.guard()
    E.open_window(codex_app())


POST = {"switch": post_switch, "undo": post_undo, "open": post_open, "remove": lambda d: A.remove(d.get("id")),
        "login": lambda d: (N.guard(), A.login_start())[1], "login-cancel": lambda d: A.login_cancel()}
POST = {**{"/api/accounts/" + k: f for k, f in POST.items()}, "/api/tools/apply": lambda d: T.apply(d.get("changes")), "/api/tools/undo": lambda d: T.undo(),
        "/api/windows/create": lambda d: E.create(), "/api/windows/login": lambda d: (N.guard(), E.login())[1], "/api/windows/use": lambda d: E.use(d.get("id")), "/api/windows/open": window_open,
        "/api/windows/close": lambda d: E.close(codex_app()), "/api/windows/remove": lambda d: E.remove()}
if hasattr(N, "page"):
    POST.update({"/api/network/confirm": lambda d: N.confirm(d.get("ip")), "/api/network/gate": lambda d: N.set_gate(d.get("on"))})


# ---------- 会话 ----------
def is_user(t):
    return t.get("thread_source") not in ("subagent", "guardian_review") and "subagent" not in str(t.get("source"))


def listed(t):
    return is_user(t) and bool(t.get("first_user_message") or t.get("name"))


def session_paths():
    """（会话号 → 原始记录，最近的在前；分段号 → 文件）"""
    physical = {S.UUID.findall(os.path.basename(f))[-1]: f for f in rollouts()}
    name = lambda f: os.path.basename(f or "").replace(".zst", "")
    files = {name(f): f for f in physical.values()}
    rows = sorted(S.load_threads().values(), key=lambda t: -t["updated_at"])
    return {t["id"]: files[name(t["rollout_path"])] for t in rows if listed(t) and name(t["rollout_path"]) in files}, physical


INDEX = Q.Index(session_paths)


def api_search(q):
    recent = lambda: [t["id"] for t in sorted(S.load_threads().values(), key=lambda t: -t["updated_at"])]
    return Q.codex(INDEX, recent, q.get("q", [""])[0], q.get("id", [None])[0], "poll" in q)


def window(messages, q):
    """长会话只显示 200 条：平时是最近的，从搜索结果打开时是那条的前后。"""
    n, at = len(messages), q.get("at", [""])[0]
    at = int(at) if at.isdecimal() and int(at) < n else None
    start = max(0, n - 200 if at is None else min(at - 60, n - 200))
    return start, [(m, 20000 if start + i != at else None) for i, m in enumerate(messages[start:start + 200])]


def api_sessions(q):
    namer, groups = S.project_namer(), collections.defaultdict(list)
    where = {n: E.short(home) for n, home in A.windows()}
    for t in S.load_threads().values():
        if not listed(t):
            continue
        project = namer(t["id"], t["cwd"] or "")[0]
        title = re.sub(r"\s+", " ", t.get("name") or t.get("title") or t.get("first_user_message") or "未命名").strip()
        groups[project].append({"id": t["id"], "title": title[:80], "updated": t["updated_at"], "archived": bool(t["archived"]),
                                "tokens": t.get("tokens_used") or 0, "model": t.get("model") or "",
                                **({"source": t["window"], "home": where[t["window"]]} if t["window"] else {})})
    out = [{"project": p, "sessions": sorted(v, key=lambda s: -s["updated"])} for p, v in groups.items()]
    return sorted(out, key=lambda g: -g["sessions"][0]["updated"])


def find_session(tid):
    """会话的目录信息、原始记录在哪，以及接上前几段要用的文件表。"""
    t = S.load_threads().get(tid) if S.UUID.fullmatch(tid or "") else None
    if not t:
        raise LookupError("没有这个会话")
    physical, base = {}, os.path.basename(t["rollout_path"]).replace(".zst", "")
    for f in rollouts():
        physical[S.UUID.findall(os.path.basename(f))[-1]] = f
    path = next((f for f in physical.values() if os.path.basename(f).replace(".zst", "") == base), None)
    if not path:
        raise LookupError("找不到原始记录")
    return t, path, physical


def turns_for_page(turns, start, end):
    """每一轮的小结都给，用来做目录；具体步骤只给页面上显示的那几轮。"""
    out = []
    for i, t in enumerate(turns):
        later = turns[i + 1]["at"] if i + 1 < len(turns) else end
        shown = t["at"] < end and later > start
        out.append({**D.total(t), **({"steps": t["steps"][:D.MANY]} if shown else {})})
    return out


def api_session(q):
    tid = q.get("id", [""])[0]
    t, path, physical = find_session(tid)
    msgs, warn = S.read_messages(path, physical, steps=True)
    turns = []
    msgs = S.pick(msgs, turns)
    start, shown = window(msgs, q)
    return {"id": tid, "cwd": (t["cwd"] or "").replace(S.HOME, "~", 1), "count": len(msgs), "warnings": sorted(set(warn)), "turns": turns_for_page(turns, start, start + len(shown)),
            "start": start, "messages": [{"who": w, "at": S.local(ts), "text": x[:most]} for (w, ts, x), most in shown]}


def home_of(t):
    return next((str(home) for name, home in A.windows() if name == t["window"]), None) if t["window"] else None


def api_export(q):
    """整段对话做成一份 Markdown，由页面保存。"""
    tid = q.get("id", [""])[0]
    t, path, physical = find_session(tid)
    home, project = home_of(t), S.project_namer()(tid, t["cwd"] or "")[0]
    title = re.sub(r"\s+", " ", t.get("name") or t.get("title") or t.get("first_user_message") or "")
    _, text, _, name, warn = S.render({"id": tid, "path": path, "physical": physical, "title": title, "project": project, "cwd": t["cwd"] or "", "archived": t["archived"],
                                       "started": datetime.fromtimestamp(t["created_at"]).astimezone().isoformat(), "resume": (f"CODEX_HOME={E.short(home)} " if home else "") + "codex resume " + tid})
    if text is None:
        raise LookupError("没有读出这段会话")
    return {"name": name + ".md", "text": text}


def post_terminal(d):
    tid = str(d.get("id") or "")
    try:
        t, _, _ = find_session(tid)
    except LookupError as e:
        raise A.AccountError(str(e))
    home = home_of(t)
    # 不带 --no-daemon 时，Codex 会留下一个后台服务，关掉终端也还在，会拦住换号
    return P.in_terminal(["codex", "resume", "--no-daemon", tid], t["cwd"] or S.HOME, {"CODEX_HOME": home} if home else None)


# ---------- 工具 ----------
def skill_info(path):
    text = Path(path).read_text("utf-8", "replace")[:6000]
    m = re.search(r"^description:\s*(.*(?:\n[ \t]+.*)*)", text, re.M)
    desc = re.sub(r"\s+", " ", m.group(1)).lstrip(" >|-").strip(" \"'") if m else ""
    return desc[:160]


def bundled(m):
    """ChatGPT 应用自己写进配置的 MCP。"""
    return any(p in f"{m.get('command', '')} {m.get('cwd', '')}" for p in (*A.APPS, "/.codex/"))


def api_tools(q):
    cfg = T.parse(A.read(T.config_file()) or b"")
    # 只给出名称和启动方式；参数和环境变量可能含密钥，不外传
    mcp = [{"id": k, "name": k, "enabled": T.mcp_on(cfg, k), "kind": "远程" if v.get("url") else "本地", "bundled": bundled(v),
            "detail": urlparse(v["url"]).hostname if v.get("url") else os.path.basename(str(v.get("command", ""))),
            "env": len(v.get("env") or {})} for k, v in (cfg.get("mcp_servers") or {}).items()]
    skills = [{"id": f, "name": os.path.basename(os.path.dirname(f)), "enabled": T.skill_on(cfg, f), "system": "/.system/" in f,
               "detail": skill_info(f)} for f in T.skill_files()]
    plugins = [{"name": k.split("@")[0], "from": k.partition("@")[2], "enabled": v.get("enabled", True)} for k, v in (cfg.get("plugins") or {}).items()]
    agents = os.path.join(CODEX, "AGENTS.md")
    return {"mcp": mcp, "skills": skills, "plugins": plugins, "model": cfg.get("model"), "undo": len(A.state().get("tools_undo") or []),
            "agents": len(Path(agents).read_text("utf-8", "replace")) if os.path.exists(agents) else 0}


def ag_session(q):
    d = G.session(q.get("id", [""])[0])
    start, shown = window(d["messages"], q)
    # Antigravity 只读得到对话，没有步骤，所以只用来做目录
    turns = [D.total({"at": i, "ask": m["text"], "steps": [], "ms": 0, "stopped": False}) for i, m in enumerate(d["messages"]) if m["who"] == "user"]
    return {**d, "turns": turns, "start": start, "messages": [{**m, "text": m["text"][:most]} for m, most in shown]}


def ag_export(q):
    d = G.session(q.get("id", [""])[0])
    title = S.safe(next((m["text"] for m in d["messages"] if m["who"] == "user"), ""), 40) or "未命名"
    text = "\n".join([f"# {title}", "", f"- 工作目录：`{d['cwd']}`", "- 来自：Antigravity", "", *(x for m in d["messages"] for x in ("---", "", "## " + ("🧑 我" if m["who"] == "user" else "🤖 Antigravity"), "", m["text"], ""))])
    return {"name": title + ".md", "text": text}


API = {"account": api_account, "accounts": api_accounts, "account-status": api_account_status, "sessions": api_sessions, "session": api_session, "session-export": api_export, "tools": api_tools, "usage": api_usage,
       "antigravity/sessions": lambda q: G.sessions(), "antigravity/session": ag_session, "antigravity/session-export": ag_export,
       "antigravity/account": lambda q: G.account("fresh" in q)}

def ag(fn):
    """Antigravity 的换号操作：先处理上次没完成的换号。"""
    def run(d):
        X.ready()
        return fn(d)
    return run


def ag_tools(q):
    files = Y.read_files()
    cfg, plugins = Y.parse(files["plugin"]), Y.installed()
    url = lambda v: v.get("serverUrl") or v.get("url") or v.get("httpUrl")
    # 和 Codex 一样，只给出名称和启动方式；参数、请求头和环境变量可能含密钥，不外传
    mcp = [{"id": k, "name": k, "enabled": not v.get("disabled", False), "kind": "远程" if url(v) else "本地",
            "detail": (urlparse(str(url(v))).hostname or "地址不明") if url(v) else os.path.basename(str(v.get("command", ""))),
            "env": len(v.get("env") or {})} for k, v in Y.parse(files["mcp"]).get("mcpServers", {}).items()]
    skills = [{"id": str(f), "name": f.parent.name, "system": own, "detail": skill_info(f)} for f, own in Y.skill_files()]
    mine = [{"id": k, "name": p.get("name") or k, "enabled": p["enabled"], "skills": len(p.get("skills") or [])} for k, p in plugins.items()]
    return {"mcp": mcp, "skills": skills, "plugins": mine + [{**p, "system": True} for p in Y.builtin_plugins(cfg) if p["id"] not in plugins], "undo": len(Y.undo_list())}


POST.update({"/api/antigravity/tools/apply": lambda d: Y.apply(d.get("changes")), "/api/antigravity/tools/undo": lambda d: Y.undo()})
API.update({"search": api_search, "antigravity/search": lambda q: Q.antigravity(q.get("q", [""])[0], q.get("id", [None])[0])})
API["stats"] = api_stats
POST["/api/costs/price"] = lambda d: C.set_price(d.get("model"), d.get("price"))
API["schemes"] = lambda q: Z.overview()
POST.update({"/api/schemes/save": lambda d: Z.save(d.get("id"), d.get("name"), d.get("apps")), "/api/schemes/use": lambda d: Z.use(d.get("id"), d.get("ticket")),
             "/api/schemes/remove": lambda d: Z.remove(d.get("id")), "/api/schemes/undo": lambda d: Z.undo()})
API["speed"] = lambda q: V.report(rollouts(), max(1, min(int(q.get("days", ["1"])[0]), 30)))
API.update({"antigravity/tools": ag_tools, "antigravity/today": lambda q: W.today(), "antigravity/accounts": lambda q: X.overview(), "antigravity/account-status": lambda q: {"running": X.running(), "login": X.login_status(), "step": P.steps.get("antigravity")}})
POST.update({"/api/antigravity/accounts/" + k: ag(f) for k, f in {
    "switch": lambda d: ag_switch(d.get("id")), "undo": ag_undo, "open": lambda d: P.open_app(X.APP),
    "remove": lambda d: X.remove(d.get("id")), "login": lambda d: X.login_start()}.items()})
POST["/api/antigravity/accounts/login-cancel"] = lambda d: X.login_cancel()
API["prompts"] = lambda q: M.overview()
POST.update({"/api/prompts/save": lambda d: M.save(d.get("id"), d.get("name"), d.get("text")), "/api/prompts/use": lambda d: M.use(d.get("app"), d.get("id")),
             "/api/prompts/remove": lambda d: M.remove(d.get("id")), "/api/prompts/undo": lambda d: M.undo()})
if hasattr(N, "page"):
    API["network"] = lambda q: N.page()
API.update({"hello": lambda q: {"app": "ai-toolbox", "network": hasattr(N, "page")}, "window": lambda q: api_window(),
            "watch": lambda q: H.overview(lambda: api_account({}), api_window, "fresh" in q)})
POST["/api/session/terminal"] = post_terminal
API["checkup"] = lambda q: K.overview()
POST.update({"/api/checkup/close": lambda d: K.close(d.get("ids")), "/api/checkup/versions": lambda d: K.look_up(), "/api/checkup/reveal": lambda d: K.reveal(d.get("path"))})
POST["/api/watch/alerts"] = lambda d: {"alerts": H.alerts(H.overview(lambda: api_account({}), api_window), api_accounts({})["saved"])}
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".png": "image/png", ".svg": "image/svg+xml"}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        # 只接受本机地址，防止外部网页借域名解析读取聊天内容
        if self.headers.get("Host", "") not in ("127.0.0.1:%d" % PORT, "localhost:%d" % PORT):
            return self.reply(403, b"forbidden", "text/plain")
        u = urlparse(self.path)
        if u.path.startswith("/api/"):
            fn = API.get(u.path[5:])
            if not fn:
                return self.reply(404, b"{}", "application/json")
            try:
                code, data = 200, fn(parse_qs(u.query))
            except LookupError as e:
                code, data = 404, {"error": str(e)}
            except A.AccountError as e:
                code, data = 409, {"error": str(e)}
            except Exception as e:
                print("接口出错", u.path, type(e).__name__, e, file=sys.stderr)
                code, data = 500, {"error": "读取失败：" + type(e).__name__}
            return self.reply(code, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")
        f = (WEB / (u.path.lstrip("/") or "index.html")).resolve()
        if WEB not in f.parents or not f.is_file() or f.suffix not in TYPES:
            return self.reply(404, b"not found", "text/plain")
        self.reply(200, f.read_bytes(), TYPES[f.suffix])

    def do_POST(self):
        # 自定义请求头加来源检查：别的网站无法替用户点“切换”
        host = self.headers.get("Host", "")
        if (host not in ("127.0.0.1:%d" % PORT, "localhost:%d" % PORT) or self.headers.get("Origin") != "http://" + host
                or self.headers.get("X-Toolbox") != "1"):
            return self.reply(403, b"{}", "application/json")
        fn = POST.get(self.path)
        if not fn:
            return self.reply(404, b"{}", "application/json")
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 <= size <= 65536:
                raise ValueError
            body = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
            code, data = 200, fn(body) or {}
        except A.AccountError as e:
            code, data = 409, {"error": str(e)}
        except ValueError:
            code, data = 400, {"error": "请求格式不对"}
        except Exception as e:
            print("接口出错", self.path, type(e).__name__, file=sys.stderr)
            code, data = 500, {"error": "操作失败：" + type(e).__name__}
        self.reply(code, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def reply(self, code, body, kind):
        self.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                     ("X-Content-Type-Options", "nosniff"), ("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'self'")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def follow_parent():
    """由菜单栏软件启动时，它退出后这里也退出；正在换号或改设置就先做完。"""
    sys.stdin.buffer.read()
    end = time.time() + 120
    while P.steps and time.time() < end:
        time.sleep(0.2)
    A.login_cancel(), X.login_cancel()
    A.folder()
    with X._lock, E._lock, A.locked(A.STORE / "toolbox.lock", 60):
        os._exit(0)


if __name__ == "__main__":
    A.recover()
    X.recover()
    E.recover()
    if os.environ.get("TOOLBOX_CHILD"):
        threading.Thread(target=follow_parent, daemon=True).start()
    print("Wrangler Deck：http://127.0.0.1:%d （按 Ctrl+C 停止）" % PORT, flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
