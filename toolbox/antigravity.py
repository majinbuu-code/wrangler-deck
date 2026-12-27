"""Antigravity：只读。

会话来自 Antigravity 自己的会话目录库；额度和登录状态来自官方命令 agy。
不读取登录令牌，也不写 Antigravity 的任何设置。
"""
import json, os, re, sqlite3, subprocess, threading, time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import accounts as A
from accounts import AccountError

DATA = Path(os.environ.get("TOOLBOX_GEMINI") or A.HOME / ".gemini")
# 桌面版的目录里也列着命令行会话，但没有正文，所以先读命令行的
SOURCES = (("antigravity-cli", "命令行"), ("antigravity", "桌面版"))
KEEP = 60  # 额度结果保留几秒，来回切换页面时不重复查询
_lock, _cache = threading.Lock(), {}


# ---------- 会话 ----------
def connect(folder):
    path = DATA / folder / "conversation_summaries.db"
    if not path.is_file():
        return None
    uri = "file:" + quote(str(path))
    try:
        c = sqlite3.connect(uri + "?mode=ro", uri=True, timeout=3)
        try:
            c.execute("select 1 from conversation_summaries limit 1").fetchall()
        except sqlite3.Error:
            c.close(); raise
    except sqlite3.OperationalError:
        # Antigravity 完全退出后没有临时文件，只读方式打不开；这时没人在写，可以按静态文件读
        if Path(str(path) + "-wal").exists():
            raise AccountError("Antigravity 的会话目录正忙，请稍后再试")
        c = sqlite3.connect(uri + "?immutable=1", uri=True)
    c.row_factory = sqlite3.Row
    return c


def rows():
    """每个会话一行，去掉两边重复的。"""
    seen, found = {}, False
    for folder, label in SOURCES:
        c = connect(folder)
        if not c:
            continue
        found = True
        with closing(c):
            for r in c.execute("select conversation_id id, title, preview, step_count, last_modified_time at, workspace_uris ws, parent_conversation_id parent from conversation_summaries"):
                seen.setdefault(r["id"], {**dict(r), "folder": folder, "source": label})
    if not found:
        raise LookupError("没有找到 Antigravity 的会话记录")
    return seen


def busy():
    """正在运行的会话数。换号会退出 Antigravity，不能打断它们。"""
    n = set()
    for folder, _ in SOURCES:
        c = connect(folder)
        if c:
            with closing(c):
                n |= {r["id"] for r in c.execute("select conversation_id id from conversation_summaries where coalesce(status, '') not in ('', 'CASCADE_RUN_STATUS_IDLE', 'CASCADE_RUN_STATUS_UNSPECIFIED') or coalesce(not_fully_idle, 0) != 0")}
    return len(n)


def workspace(text):
    try:
        uri = (json.loads(text or "[]") or [""])[0]
        u = urlparse(uri)
        return unquote(u.path).rstrip("/") if u.scheme == "file" else ""
    except (ValueError, TypeError, IndexError, KeyError, AttributeError):
        return ""


def project(path):
    return "未归类" if not path else "用户文件夹" if path == str(A.HOME) else os.path.basename(path)


def title(r):
    text = " ".join((r["title"] or r["preview"] or "").split())
    return text[:80] or "未命名会话"


def updated(r):
    try:
        return datetime.fromisoformat(r["at"]).timestamp()
    except (TypeError, ValueError):
        return 0


def sessions():
    groups, children = {}, 0
    for r in rows().values():
        if r["parent"]:  # Antigravity 自己派出去的子会话，正文不在目录里
            children += 1
            continue
        if not r["step_count"] and not r["title"] and not r["preview"]:
            continue
        groups.setdefault(project(workspace(r["ws"])), []).append(
            {"id": r["id"], "title": title(r), "updated": updated(r), "archived": False, "source": r["source"]})
    out = [{"project": k, "sessions": sorted(v, key=lambda s: -s["updated"])} for k, v in groups.items()]
    out.sort(key=lambda g: -g["sessions"][0]["updated"])
    return {"groups": out, "children": children}


def pieces(body, offsets):
    """offsets 是 [[第几步, 从第几个字节开始], …]"""
    data = (body or "").encode()
    marks = json.loads(offsets) if offsets else []
    for n, (step, start) in enumerate(marks):
        end = marks[n + 1][1] if n + 1 < len(marks) else len(data)
        text = data[start:end].decode("utf-8", "replace").strip()
        if text:
            yield step, text


def session(sid):
    r = rows().get(sid) if re.fullmatch(r"[0-9a-fA-F-]{36}", sid or "") else None
    if not r:
        raise LookupError("没有找到这段会话")
    steps, warnings = {}, []
    with closing(connect(r["folder"])) as c:
        for x in c.execute("select user_body ub, agent_body ab, user_step_byte_offsets uo, agent_step_byte_offsets ao from conversations_fts where conversation_id=? and chunk_index>=0 order by chunk_index", (sid,)):
            for who, body, marks in (("user", x["ub"], x["uo"]), ("ai", x["ab"], x["ao"])):
                try:
                    for step, text in pieces(body, marks):
                        steps[step, who] = text
                except (ValueError, TypeError):
                    warnings = ["有一部分内容没读出来"]
    messages = []
    for (_, who), text in sorted(steps.items(), key=lambda x: x[0][0]):
        if messages and who == "ai" == messages[-1]["who"]:
            messages[-1]["text"] += "\n\n" + text
        else:
            messages.append({"who": who, "text": text, "at": ""})
    if not messages and not warnings:
        warnings = ["Antigravity 还没有为这段会话整理出文字内容"]
    path = workspace(r["ws"])
    return {"cwd": path.replace(str(A.HOME), "~", 1) if path else "没有记录项目", "count": len(messages),
            "messages": messages, "warnings": warnings, "source": r["source"]}


# ---------- 账号和额度 ----------
def binary():
    for p in (os.environ.get("TOOLBOX_AGY"), A.HOME / ".local/bin/agy", "/opt/homebrew/bin/agy", "/usr/local/bin/agy"):
        if p and os.access(p, os.X_OK):
            return str(p)
    raise AccountError("没有找到 Antigravity 的命令行工具 agy，暂时查不了额度")


def run(*args, env=None):
    try:
        return subprocess.run([binary(), *args], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, cwd=A.HOME, env=env)
    except subprocess.TimeoutExpired:
        raise AccountError("查询超时，请检查网络后再试")
    except (OSError, UnicodeDecodeError):
        raise AccountError("Antigravity 的命令行工具没有正常运行")


NAMES = {"Gemini Models": "Gemini 模型", "Claude and GPT models": "Claude 和 GPT 模型"}
WINDOWS = {"5h": "5 小时", "weekly": "7 天"}


def bucket(b):
    left = min(1.0, max(0.0, float(b["remaining_fraction"])))
    try:
        reset = datetime.fromisoformat(b["reset_time"].replace("Z", "+00:00")).astimezone().strftime("%m-%d %H:%M")
    except (KeyError, ValueError, AttributeError):
        reset = ""
    return {"label": WINDOWS.get(b.get("window"), str(b.get("name") or "")), "used": round((1 - left) * 100, 1), "resets": reset}


def parse_usage(text):
    try:
        groups = json.loads(text)["command"]["data"]["groups"]
        out = [{"name": NAMES.get(g["name"], g["name"]), "limits": sorted(map(bucket, g["buckets"]), key=lambda b: b["label"] != "5 小时")} for g in groups]
    except (ValueError, KeyError, TypeError, AttributeError):
        out = None
    if not out:
        raise AccountError("看不懂 Antigravity 返回的额度，可能是版本变了")
    return out


def account(fresh=False, keep=KEEP):
    with _lock:
        if not fresh and _cache and time.time() - _cache["t"] < keep:
            return _cache["data"]
        s = run("login", "--status")
        if s.returncode:
            return {"signedIn": False}
        email = re.search(r"[\w.+-]+@[\w.-]+\w", s.stdout + s.stderr)
        u = run("usage", "--json")
        if u.returncode:
            from antigravity_accounts import reason  # 放在这里，免得互相导入
            raise AccountError(reason((u.stdout + u.stderr).encode()) or "Antigravity 没有返回额度，请稍后再试")
        data = {"signedIn": True, "email": A.mask(email[0]) if email else "已登录", "groups": parse_usage(u.stdout), "at": time.strftime("%H:%M")}
        _cache.update(t=time.time(), data=data)
        return data
