#!/usr/bin/env python3
"""把 Codex 会话按项目整理成 Markdown。只读 ~/.codex，只写本文件夹。

用法: organize.py [--out 目录] [--limit N]
"""
import argparse, collections, glob, hashlib, json, os, re, shutil, sqlite3, subprocess, sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

import steps as D

os.umask(0o077)  # 聊天内容只允许本人读取
HOME = os.path.expanduser("~")
CODEX = os.environ.get("CODEX_HOME") or os.path.join(HOME, ".codex")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
ZSTD = shutil.which("zstd") or next((p for p in ("/opt/homebrew/bin/zstd", "/usr/local/bin/zstd") if os.path.exists(p)), None)
TEMP, HOMELESS = "临时对话", "主目录（未归项目）"
extra = lambda: []  # 另开的 Codex 窗口：[(名字, 文件夹)]，由 server.py 填上


def homes(): return [("", CODEX), *extra()]


def window_finder():
    """返回一个函数：会话文件 → 它来自哪个窗口。主窗口是空字。"""
    pairs = [(n, h + "/") for n, h in extra()]
    return lambda path: next((n for n, h in pairs if path.startswith(h)), "")


def stream(path):
    """逐行读取，兼容 .jsonl 和 .jsonl.zst。"""
    if not path.endswith(".zst"):
        with open(path, "rb") as f:
            yield from f
        return
    if not ZSTD:
        raise RuntimeError("需要 zstd，请先运行: brew install zstd")
    p = subprocess.Popen([ZSTD, "-dcq", "--long=27", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    done = False
    try:
        yield from p.stdout
        done = True
    finally:
        p.stdout.close()
        if p.wait() != 0 and done:
            raise RuntimeError("解压失败: " + path)


def header(path):
    lines = stream(path)
    try:
        m = json.loads(next(lines))
    finally:
        lines.close()
    if m.get("type") != "session_meta":
        raise ValueError("第一行不是 session_meta: " + path)
    return m["payload"]


def text_of(content):
    out = []
    for c in content or []:
        if not isinstance(c, dict):
            continue
        if c.get("text"):
            out.append(c["text"])
        elif "image" in str(c.get("type", "")).lower():
            out.append("[图片]")
    return "\n".join(out).strip()


REQUEST = re.compile(r"^## My request(?: for Codex)?:", re.M)


def clean_user(t):
    """去掉 Codex 自动附在前面的浏览器状态、文件清单等，只留用户说的话。"""
    t = t.strip()
    m = REQUEST.search(t) if t.startswith(("<", "#")) else None
    return t[m.end():].strip() if m else t


def read_messages(path, physical, end=None, depth=0, steps=False):
    """返回 [(来源, 时间, 文本)]。会话被拆成多段时，先接上前一段。

    steps 为真时，还带上每一步 ("st", 时间, 步骤) 和每轮结束 ("tc", 时间, {"ms", "stopped"})。
    """
    out, warn, cwd, seen = [], [], "", set()
    last = -1
    for i, line in enumerate(stream(path)):
        head = line[:400]
        if i and end is None and b'"event_msg"' not in head and b'"response_item"' not in head:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            warn.append("有一行无法解析")
            continue
        n = d.get("ordinal", i)
        if end is not None and n >= end:
            break
        last = n
        p = d.get("payload") or {}
        ts, kind, sub = d.get("timestamp", ""), d.get("type"), p.get("type")
        if kind == "session_meta" and i == 0:
            base, cwd = p.get("history_base"), p.get("cwd") or ""
            if base:
                prev = physical.get(base["thread_id"])
                if prev and depth < 50:
                    msgs, w = read_messages(prev, physical, base["end_ordinal_exclusive"], depth + 1, steps)
                    out += msgs
                    warn += w
                else:
                    warn.append("找不到更早的一段历史")
        elif kind == "event_msg":
            if sub == "user_message":
                out.append(("ue", ts, clean_user(p.get("message") or "")))
            elif sub == "agent_message":
                out.append(("ae", ts, (p.get("message") or "").strip()))
            elif sub == "item_completed" and (p.get("item") or {}).get("type") == "UserMessage":
                out.append(("ue", ts, clean_user(text_of(p["item"].get("content")))))
            elif steps and sub == "item_completed" and p["item"].get("id") not in seen:
                seen.add(p["item"].get("id"))
                try:
                    one = D.step(p["item"], cwd)
                except (AttributeError, TypeError, KeyError, IndexError):
                    one = None      # 新版本换了写法时，只少一步，不影响看对话
                    warn.append("有的步骤没读出来")
                if one:
                    out.append(("st", ts, one))
            elif steps and sub in ("task_complete", "turn_aborted"):
                out.append(("tc", ts, {"ms": p.get("duration_ms") or 0, "stopped": sub == "turn_aborted"}))
        elif kind == "response_item" and sub == "message":
            t = text_of(p.get("content"))
            if p.get("role") == "assistant":
                out.append(("ar", ts, t))
            elif p.get("role") == "user" and not t.startswith(("<", "# AGENTS.md")):
                out.append(("ur", ts, clean_user(t)))
    if end is not None and last != end - 1:
        warn.append("前一段历史可能不完整")
    return out, warn


def pick(msgs, turns=None):
    """只留你和 Codex 说的话。给了 turns 时，把每一轮的步骤整理进去，at 是这一轮第一条消息的序号。"""
    kinds = {k for k, _, t in msgs if t}
    user = "ue" if "ue" in kinds else "ur"
    bot = "ar" if "ar" in kinds else "ae"
    out = []
    for k, ts, t in msgs:
        if turns is not None and k in ("st", "tc"):
            if not turns:
                turns.append({"at": 0, "ask": "", "steps": [], "ms": 0, "stopped": False})
            if k == "st":
                turns[-1]["steps"].append(t)
            else:
                turns[-1]["ms"] += t["ms"]
                turns[-1]["stopped"] = t["stopped"]
        if not t or k not in (user, bot):
            continue
        who = "user" if k == user else "bot"
        if out and out[-1][0] == who and out[-1][2] == t:
            continue
        out.append((who, ts, t))
        if turns is not None and who == "user":
            turns.append({"at": len(out) - 1, "ask": t, "steps": [], "ms": 0, "stopped": False})
    return out


def local(ts):
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return ""


def safe(s, n):
    s = re.sub(r'[\\/:*?"<>|#\[\]\x00-\x1f\x7f]+', " ", s or "")
    s = re.sub(r"\s+", " ", s).strip(" .")
    while len(s[:n].encode()) > 150:
        n -= 1
    return s[:n].strip(" .")


def render(job):
    try:
        turns = []
        msgs, warn = read_messages(job["path"], job["physical"], steps=True)
        msgs = pick(msgs, turns)
    except Exception as e:
        return job["id"], None, 0, "", ["读取失败: %s" % e]
    first = next((t for w, _, t in msgs if w == "user"), "")
    title = safe(job["title"] or first, 40) or "未命名"
    L = ["# " + title, "", "- 项目：" + job["project"], "- 工作目录：`%s`" % job["cwd"].replace(HOME, "~", 1),
         "- 开始时间：" + local(job["started"]), "- 会话 ID：`%s`" % job["id"],
         "- 继续这个会话：`%s`" % (job.get("resume") or "codex resume " + job["id"]),
         "- 原始记录：`%s`" % job["path"].replace(HOME, "~", 1)]
    if job["archived"]:
        L.append("- 状态：已归档")
    L += ["- ⚠️ " + w for w in sorted(set(warn))] + ["", "> 只含你和 Codex 的对话文字，以及每一轮的小结；具体命令和结果请看原始记录。", ""]
    prev, did = None, {t["at"]: D.words(D.total(t)) for t in turns}
    for i, (who, ts, t) in enumerate(msgs):
        if who != prev:
            L += ["---", "", "## %s · %s" % ("🧑 我" if who == "user" else "🤖 Codex", local(ts)), ""]
        L += [t, ""]
        if did.get(i):
            L += ["*Codex " + did[i] + "*", ""]
        prev = who
    return job["id"], "\n".join(L), sum(w == "user" for w, _, _ in msgs), title, sorted(set(warn))


def load_threads():
    """所有窗口的会话；window 是来自哪个窗口，主窗口是空字。"""
    out = {}
    for name, home in homes():
        try:
            rows = threads_in(home)
        except sqlite3.Error as e:
            if not name:
                raise
            print("暂时读不了会话目录：" + name, type(e).__name__, file=sys.stderr)  # 新窗口第一次打开时，表还没建好
            continue
        for tid, t in rows.items():
            out.setdefault(tid, {**t, "window": name})
    return out


def threads_in(home):
    db = os.path.join(home, "state_5.sqlite")
    if not os.path.exists(db):
        return {}
    c = sqlite3.connect("file:%s?mode=ro" % db, uri=True, timeout=5)
    c.row_factory = sqlite3.Row
    try:
        return {r["id"]: dict(r) for r in c.execute("SELECT * FROM threads")}
    finally:
        c.close()


def project_namer():
    projects, assigned = {}, {}
    for _, home in homes():     # 同一个文件夹在两个窗口里归到同一个项目，名字以主窗口为准
        try:
            with open(os.path.join(home, ".codex-global-state.json"), encoding="utf-8") as f:
                g = json.load(f)
        except (OSError, ValueError):
            continue
        projects = {**(g.get("local-projects") or {}), **projects}
        assigned = {**(g.get("thread-project-assignments") or {}), **assigned}
    roots = sorted(((r.rstrip("/"), p.get("name")) for p in projects.values() for r in p.get("rootPaths") or [] if p.get("name")),
                   key=lambda x: -len(x[0]))

    def name(tid, cwd):
        p = projects.get((assigned.get(tid) or {}).get("projectId"))
        if p and p.get("name"):
            return p["name"], None
        cwd = cwd.rstrip("/")
        for r, n in roots:
            if r != HOME and (cwd == r or cwd.startswith(r + "/")):
                return n, None
        if cwd in ("", HOME):
            return HOMELESS, None
        if cwd.startswith(HOME + "/Documents/Codex/"):
            return TEMP, None
        return os.path.basename(cwd) or HOMELESS, cwd
    return name


def sha(b):
    return hashlib.sha256(b).hexdigest()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".tmp-%d" % os.getpid())
    tmp.write_bytes(data)
    os.replace(tmp, path)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--out", default=str(Path(__file__).resolve().parent.parent))
    a.add_argument("--limit", type=int)
    a = a.parse_args()
    out = Path(a.out)
    files = [f for d in ("sessions", "archived_sessions") for f in glob.glob(os.path.join(CODEX, d, "**", "rollout-*"), recursive=True)
             if f.endswith((".jsonl", ".jsonl.zst"))]
    threads, namer = load_threads(), project_namer()
    physical, logical = {}, collections.defaultdict(list)
    for f in sorted(files):
        u = UUID.findall(os.path.basename(f))
        if u:
            if u[-1] not in physical or not f.endswith(".zst"):
                physical[u[-1]] = f
            logical[u[0]].append(f)

    jobs, skipped, failed = [], 0, []
    plain = lambda p: os.path.basename(p or "").replace(".zst", "")
    for tid, fs in logical.items():
        row = threads.get(tid, {})
        head = [f for f in fs if plain(f) == plain(row.get("rollout_path"))]
        path = (head or sorted(fs, key=os.path.getmtime))[-1]
        try:
            m = header(path)
        except Exception as e:
            failed.append("%s: %s" % (path, e))
            continue
        if m.get("thread_source") in ("subagent", "guardian_review") or isinstance(m.get("source"), dict) or m.get("source") == "subagent":
            skipped += 1
            continue
        cwd = row.get("cwd") or m.get("cwd") or ""
        name, by_path = namer(tid, cwd)
        jobs.append(dict(id=tid, path=path, cwd=cwd, project=name, by_path=by_path, physical=physical,
                         title=row.get("name") or row.get("title") or "", started=m.get("timestamp") or "",
                         active=row.get("updated_at") or os.path.getmtime(path),
                         archived="/archived_sessions/" in path))
    # 不同路径但同名的文件夹，加上级目录名区分
    seen = collections.defaultdict(set)
    for j in jobs:
        seen[j["project"]].add(j["by_path"])
    for j in jobs:
        if j["by_path"] and len(seen[j["project"]]) > 1:
            j["project"] += "（%s）" % os.path.basename(os.path.dirname(j["by_path"]))
        j["project"] = safe(j["project"], 60) or HOMELESS
    jobs.sort(key=lambda j: j["active"], reverse=True)
    jobs = jobs[:a.limit] if a.limit else jobs

    state_file = out / "_工具" / "state.json"
    state = json.loads(state_file.read_text("utf-8")) if state_file.exists() else {}
    listing, counts = collections.defaultdict(list), collections.Counter()
    with ProcessPoolExecutor(max_workers=4) as ex:
        for j, (tid, text, turns, title, warn) in zip(jobs, ex.map(render, jobs)):
            if text is None:
                failed.append("%s: %s" % (tid, warn[0]))
                continue
            if not turns:
                counts["空会话"] += 1
                continue
            counts["有提示"] += bool(warn)
            rel = "%s/%s %s [%s].md" % (j["project"], local(j["started"])[:10], title, tid[-6:])
            data, dest, old = text.encode("utf-8", "replace"), out / rel, state.get(tid)
            if old:
                op = out / old["path"]
                if op.exists() and sha(op.read_bytes()) != old["sha"]:
                    # 你手动改过的文件：改名保留，绝不覆盖
                    keep, i = op.with_name(op.stem + "（我改过）.md"), 2
                    while keep.exists():
                        keep, i = op.with_name(op.stem + "（我改过%d）.md" % i), i + 1
                    op.rename(keep)
                    counts["保留手改"] += 1
                elif op.exists() and old["path"] != rel:
                    op.unlink()
            if not (dest.exists() and dest.read_bytes() == data):
                write(dest, data)
                counts["写入"] += 1
            state[tid] = {"path": rel, "sha": sha(data)}
            counts["会话"] += 1
            listing[j["project"]].append((datetime.fromtimestamp(j["active"]).strftime("%Y-%m-%d %H:%M"), title, turns, os.path.basename(rel), j["archived"]))
    if state:
        write(state_file, json.dumps(state, ensure_ascii=False, indent=1).encode())
    link = lambda s: "<%s>" % s
    idx = ["# Codex 会话目录（按项目）", "", "更新时间：%s · %d 个项目 · %d 个会话" % (datetime.now().strftime("%Y-%m-%d %H:%M"), len(listing), counts["会话"]),
           "", "| 项目 | 会话数 | 最近聊天 |", "|---|---|---|"]
    for p, rows in sorted(listing.items(), key=lambda x: x[1][0][0], reverse=True):
        idx.append("| [%s](%s) | %d | %s |" % (p, link(p + "/00_目录.md"), len(rows), rows[0][0]))
        sub = ["# " + p, "", "| 最近聊天 | 会话 | 我发了几条 |", "|---|---|---|"]
        sub += ["| %s | [%s](%s)%s | %d |" % (t, n, link(f), "（已归档）" if ar else "", k) for t, n, k, f, ar in rows]
        write(out / p / "00_目录.md", "\n".join(sub + [""]).encode())
    write(out / "目录.md", "\n".join(idx + [""]).encode())
    print("完成：%d 个项目，%d 个会话，本次写入 %d 个文件" % (len(listing), counts["会话"], counts["写入"]))
    print("跳过：子任务/审查会话 %d 个，没有你发言的会话 %d 个" % (skipped, counts["空会话"]))
    if counts["有提示"] or counts["保留手改"]:
        print("历史不完整的 %d 个（文件开头有 ⚠️），你手动改过并保留的 %d 个" % (counts["有提示"], counts["保留手改"]))
    for f in failed:
        print("失败：" + f)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
