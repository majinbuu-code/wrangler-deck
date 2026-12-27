"""项目方案：把提示词、MCP、技能和插件现在的开关存成一套，以后一键换回来。

真正的修改都交给 prompts.py、tools.py、antigravity_tools.py，它们各自会备份、核对、出错退回。
这里只负责：算出要改什么 → 记下切换前的样子 → 依次修改 → 有一步失败就把前面的撤回。
方案里没有的新工具保持原样；方案里有、但已经卸载的工具跳过。
"""
import contextlib, hashlib, json, threading, uuid

import accounts as A
import antigravity_tools as Y
import apps as P
import prompts as M
import tools as T
from accounts import AccountError as SchemeError

NAMES, MAX_ITEMS = M.NAMES, 50
KINDS = {"mcp": "MCP", "skill": "技能", "plugin": "插件"}
_lock = threading.Lock()


def library(): return A.STORE / "schemes.json"
def last(): return A.STORE / "schemes-last.json"


def good_part(p):
    ok = isinstance(p, dict) and isinstance(p.get("tools"), list) and all(
        isinstance(t, dict) and t.get("kind") in KINDS and isinstance(t.get("id"), str) and isinstance(t.get("name"), str) and isinstance(t.get("on"), bool) for t in p["tools"])
    q = p.get("prompt") if ok else None
    return ok and (q is None or isinstance(q, dict) and isinstance(q.get("id"), str) and isinstance(q.get("name"), str))


def good_apps(a): return isinstance(a, dict) and bool(a) and all(k in NAMES and good_part(v) for k, v in a.items())


def items():
    if A.read(library()) is None:
        return []
    out = A.load_json(library(), None)
    if not isinstance(out, list) or not all(isinstance(x, dict) and isinstance(x.get("id"), str) and isinstance(x.get("name"), str) and good_apps(x.get("apps")) for x in out):
        raise SchemeError("读不懂保存的方案，没有改动")
    return out


def last_step():
    u = A.load_json(last(), None)
    return u if isinstance(u, dict) and isinstance(u.get("label"), str) and good_apps(u.get("apps")) else None


# ---------- 现在的状态 ----------
def tools_now(app):
    row = lambda kind, key, name, on: {"kind": kind, "id": key, "name": name, "on": bool(on)}
    if app == "codex":
        cfg = T.parse(A.read(T.config_file()) or b"")
        return [row("mcp", k, k, T.mcp_on(cfg, k)) for k in cfg.get("mcp_servers") or {}] + \
               [row("skill", f, f.split("/")[-2], T.skill_on(cfg, f)) for f in T.skill_files()]
    files, plugins = Y.read_files(), Y.installed()
    cfgs = {k: Y.parse(v) for k, v in files.items()}
    return [row("mcp", k, k, Y.mcp_on(cfgs["mcp"], k)) for k in cfgs["mcp"].get("mcpServers", {})] + \
           [row("plugin", k, str(p.get("name") or k), Y.is_on(cfgs, plugins, {"kind": "plugin", "id": k})) for k, p in plugins.items()]


def now(app, lib):
    """other：正在用的提示词还没存进工具箱。"""
    text = M.text_of(app)
    used = M.using(app, lib, text)
    return {"prompt": next(({"id": x["id"], "name": x["name"]} for x in lib if x["id"] == used), None),
            "other": bool(text and text.strip() and not used), "tools": tools_now(app)}


def look(apps):
    lib, state, errors = M.items(), {}, {}
    for app in apps:
        try:
            state[app] = now(app, lib)
        except SchemeError as e:
            errors[app] = str(e)
        except OSError:
            errors[app] = f"没能读取 {NAMES[app]} 的配置"
    return lib, state, errors


# ---------- 要改什么 ----------
def plan(apps, state, lib):
    """返回 {应用: {changes, prompt, gone}}。prompt 是 (原来, 换成)，None 表示不用换。"""
    out, names = {}, {x["id"]: x["name"] for x in lib}
    for app, want in apps.items():
        have = {(t["kind"], t["id"]): t for t in state[app]["tools"]}
        changes = [{"kind": t["kind"], "id": t["id"], "name": t["name"], "enabled": t["on"]} for t in want["tools"]
                   if (t["kind"], t["id"]) in have and have[t["kind"], t["id"]]["on"] != t["on"]]
        gone, prompt = [t["name"] for t in want["tools"] if (t["kind"], t["id"]) not in have], None
        if "prompt" in want:
            q, p = want["prompt"], state[app]["prompt"]
            if q and q["id"] not in names:
                raise SchemeError(f"方案里的提示词“{q['name']}”已经删除，请用现在的状态更新这个方案")
            if state[app]["other"] or (q or {}).get("id") != (p or {}).get("id"):
                prompt = ("还没存过的提示词" if state[app]["other"] else p["name"] if p else "不用提示词",
                          names[q["id"]] if q else "不用提示词")
        out[app] = {"changes": changes, "prompt": prompt, "gone": gone}
    return out


def lines(p):
    out = [{"app": app, "text": f"提示词：{x['prompt'][0]} → {x['prompt'][1]}"} for app, x in p.items() if x["prompt"]]
    return out + [{"app": app, "text": f"{'开启' if c['enabled'] else '停用'} {KINDS[c['kind']]}：{c['name']}"} for app, x in p.items() for c in x["changes"]]


def ticket(p): return hashlib.sha256(json.dumps(p, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def summary(part, names=None):
    q = part.get("prompt")
    count = {k: [sum(t["on"] for t in part["tools"] if t["kind"] == k), sum(t["kind"] == k for t in part["tools"])] for k in KINDS}
    return {"prompt": (names or {}).get(q["id"], q["name"]) if q else None, "tools": count}


def overview():
    lib, state, errors = look(NAMES)
    names, out = {x["id"]: x["name"] for x in lib}, []
    for x in items():
        row = {"id": x["id"], "name": x["name"], "apps": {a: summary(p, names) for a, p in x["apps"].items()},
               "problem": next((errors[a] for a in x["apps"] if a in errors), ""), "lines": [], "gone": [], "current": False, "ticket": None}
        if not row["problem"]:
            try:
                p = plan(x["apps"], state, lib)
                row.update(lines=lines(p), gone=[n for v in p.values() for n in v["gone"]], ticket=ticket(p))
                row["current"] = not row["lines"]
            except SchemeError as e:
                row["problem"] = str(e)
        out.append(row)
    u = last_step()
    return {"schemes": out, "undo": u["label"] if u else None,
            "now": {a: {**summary(state[a]), "other": state[a]["other"], "error": ""} if a in state else {"error": errors[a]} for a in NAMES}}


# ---------- 保存和切换 ----------
@contextlib.contextmanager
def session(step="正在处理方案…"):
    if not _lock.acquire(blocking=False):
        raise SchemeError("正在处理另一个方案，请稍等")
    P.steps["scheme"] = step    # 软件退出前会等它做完
    try:
        A.folder()
        with A.locked(A.STORE / "schemes.lock"):
            yield items()
    except OSError as e:
        raise SchemeError(f"读写文件失败（{e.strerror or type(e).__name__}）") from e
    finally:
        P.steps.pop("scheme", None)
        _lock.release()


def find(all_, sid):
    x = next((x for x in all_ if x["id"] == sid), None)
    if not x:
        raise SchemeError("这个方案已经不在了，请刷新页面")
    return x


def collect(apps, state):
    """正在用的提示词没存过时先存进工具箱，这样以后才换得回来。应用自己的文件不动。"""
    kept = []
    for app in [a for a in apps if state[a]["other"]]:
        lib = M.items()
        text = M.text_of(app)
        if not M.using(app, lib, text):  # 两边内容一样时，前面已经存过了
            name = M.free_name(lib, f"{NAMES[app]} 原来的提示词")
            try:
                M.save(None, name, text)
            except SchemeError as e:
                raise SchemeError(f"{NAMES[app]} 现在的提示词没能存进 Wrangler Deck：{e}") from e
            kept.append(name)
    return kept


def check(apps):
    lib, state, errors = look(apps)
    if errors:
        raise SchemeError(next(iter(errors.values())))
    return lib, state


def save(sid, name, apps=None):
    """有 apps：把这些应用现在的状态存下来；没有：只改名。"""
    with session() as all_:
        old = find(all_, sid) if sid else None
        name = " ".join(name.split()) if isinstance(name, str) else ""
        if not name or len(name) > 40:
            raise SchemeError("请起一个 40 字以内的名字")
        if any(x["name"] == name and x["id"] != sid for x in all_):
            raise SchemeError("已经有同名的方案，换个名字吧")
        if not old and len(all_) >= MAX_ITEMS:
            raise SchemeError(f"最多保存 {MAX_ITEMS} 个方案")
        parts, kept = old["apps"] if old else None, []
        if apps is not None or not old:
            if not isinstance(apps, list) or not apps or not all(isinstance(a, str) and a in NAMES for a in apps):
                raise SchemeError("请至少选一个软件")
            apps = [a for a in NAMES if a in apps]
            kept = collect(apps, check(apps)[1])
            state = check(apps)[1]
            if any(state[a]["other"] for a in apps):
                raise SchemeError("提示词刚被其他程序改过，请再试一次")
            parts = {a: {"prompt": state[a]["prompt"], "tools": state[a]["tools"]} for a in apps}
        new = {"id": sid or uuid.uuid4().hex[:12], "name": name, "apps": parts}
        A.save_json(library(), [new if x["id"] == sid else x for x in all_] if old else [*all_, new])
        return {"id": new["id"], "kept": kept}


def remove(sid):
    with session() as all_:
        find(all_, sid)
        A.save_json(library(), [x for x in all_ if x["id"] != sid])
        return {}


def change_tools(app, changes):
    (T if app == "codex" else Y).apply([{k: c[k] for k in ("kind", "id", "enabled")} for c in changes])


def carry_out(apps, label, seen, record):
    lib, state = check(apps)
    p = plan(apps, state, lib)
    if seen is not None and seen != ticket(p):
        raise SchemeError("刚才有设置变了，请重新看一遍要改的内容")
    if not lines(p):
        if not record:
            last().unlink(missing_ok=True)
        return {"changed": 0, "gone": sum(len(x["gone"]) for x in p.values()), "kept": []}
    kept = collect([a for a in p if p[a]["prompt"]], state)
    lib, state = check(apps)
    p = plan(apps, state, lib)
    if any(state[a]["other"] and p[a]["prompt"] for a in p):
        raise SchemeError("提示词刚被其他程序改过，请再试一次")
    # 只记这次会动到的项目；先写好再动手，中途断电也能撤销
    before = {a: {**({"prompt": state[a]["prompt"]} if x["prompt"] else {}),
                  "tools": [{"kind": c["kind"], "id": c["id"], "name": c["name"], "on": not c["enabled"]} for c in x["changes"]]}
              for a, x in p.items() if x["prompt"] or x["changes"]}
    old_last, done = A.read(last()), []
    if record:
        A.save_json(last(), {"label": label, "apps": before})
    try:
        for app in ("antigravity", "codex"):
            if app in p and p[app]["changes"]:
                change_tools(app, p[app]["changes"])
                done.append(app)
        picks = {a: (apps[a]["prompt"] or {}).get("id") for a in p if p[a]["prompt"]}
        if picks:
            M.choose(picks, label)
        if not record:
            last().unlink(missing_ok=True)
    except BaseException as e:
        stuck = []
        for app in reversed(done):
            try:
                change_tools(app, [{**c, "enabled": not c["enabled"]} for c in p[app]["changes"]])
            except Exception:
                stuck.append(NAMES[app])
        if stuck:   # 留着记录，用户还能点“撤销”再试
            raise SchemeError(f"切换没有完成，{'、'.join(stuck)} 的开关也没能自动恢复。请点“撤销”再试一次") from e
        with contextlib.suppress(OSError):
            A.atomic_write(last(), old_last) if old_last is not None else last().unlink(missing_ok=True)
        if not isinstance(e, Exception):
            raise
        why = str(e) if isinstance(e, SchemeError) else "读写文件失败"
        raise SchemeError(f"没有切换，其他设置已恢复原样。原因：{why}") from e
    return {"changed": len(lines(p)), "gone": sum(len(x["gone"]) for x in p.values()), "kept": kept}


def use(sid, seen=None):
    with session("正在切换方案…") as all_:
        x = find(all_, sid)
        return {"name": x["name"], **carry_out(x["apps"], f"换成方案“{x['name']}”", seen, True)}


def undo():
    with session("正在撤销…"):
        u = last_step()
        if not u:
            raise SchemeError("没有可以撤销的切换")
        return {"label": u["label"], **carry_out(u["apps"], f"撤销“{u['label']}”", None, False)}
