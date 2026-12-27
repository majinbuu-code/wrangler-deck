"""会话里每一轮做了什么：从 Codex 记录的步骤里，挑出给人看的部分。只读，不改记录。

一轮从你发一句话开始，到你发下一句话之前。
"""
import os, re

HOME = os.path.expanduser("~")
LINE, NOTE = 240, 400       # 一步最多显示多少字；失败原因最多多少字
MANY = 300                  # 一轮最多列出多少步，多的只报数量
LOOK = {"read", "search", "list_files"}
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def short(path, cwd=""):
    path = str(path)
    if cwd and path.startswith(cwd.rstrip("/") + "/"):
        return path[len(cwd.rstrip("/")) + 1:]
    return path.replace(HOME, "~", 1) if path.startswith(HOME) else path


def cut(text, n=LINE):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text[:n] + "…" if len(text) > n else text


def script(text):
    """命令保留换行，最多四行。"""
    lines = [x.rstrip() for x in str(text or "").strip().splitlines() if x.strip()]
    out = "\n".join(lines[:4])
    return out[:LINE] + "…" if len(out) > LINE else out + ("\n…" if len(lines) > 4 else "")


def plain(text):
    """目录里只要文字，不要链接的写法。"""
    return re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)


def tail(text):
    """失败原因一般在输出的最后。"""
    text = ANSI.sub("", str(text or "")).strip()
    return "…" + text[-NOTE:] if len(text) > NOTE else text


def changed(path, c, cwd):
    kind, move = c.get("type"), c.get("move_path")
    if kind == "add":
        add, less = len((c.get("content") or "").splitlines()), 0
    else:
        lines = (c.get("unified_diff") or "").splitlines()
        add = sum(x.startswith("+") and not x.startswith("+++ ") for x in lines)
        less = sum(x.startswith("-") and not x.startswith("--- ") for x in lines)
    return {"name": short(move or path, cwd), "how": {"add": "新建", "delete": "删除"}.get(kind, "改名" if move else "修改"), "add": add, "del": less}


def step(item, cwd=""):
    """一条步骤记录 → {"kind", "text", "failed", "note"}；不用给人看的返回 None。"""
    t, bad = item.get("type"), item.get("status") in ("failed", "declined")
    made = lambda kind, text, failed=False, note="", **more: {"kind": kind, "text": cut(text), "failed": bool(failed), "note": note if failed else "", **more}
    if t == "CommandExecution":
        cmd, out, code = item.get("command") or [""], item.get("aggregated_output") or "", item.get("exit_code")
        look = bool(item.get("parsed_cmd")) and all(x.get("type") in LOOK for x in item["parsed_cmd"])
        if look and code == 1 and not out.strip():
            bad, code = False, 0            # 只是没有搜到
        text, failed = cmd[-1] if isinstance(cmd, list) else cmd, bad or code not in (0, None)
        if text.lstrip().startswith("apply_patch") and not failed:
            return None                     # 改文件另有一条记录，不重复算
        return {**made("look" if look else "cmd", "", failed, tail(out) or (f"退出码 {code}" if code else "没有执行")), "text": script(text)}
    if t == "FileChange":
        files = [changed(p, c, cwd) for p, c in (item.get("changes") or {}).items()]
        return made("edit", "、".join(f["name"] for f in files), bad, tail(item.get("stderr")) or "没有改成", files=files)
    if t == "McpToolCall":
        result, args = item.get("result") or {}, item.get("arguments")
        title = args.get("title") if isinstance(args, dict) else ""
        said = " ".join(str(c.get("text") or "") for c in result.get("content") or [] if isinstance(c, dict)) if isinstance(result, dict) else ""
        failed = bad or (isinstance(result, dict) and result.get("isError"))
        return made("tool", f"{item.get('server')} · {item.get('tool')}" + (f"：{title}" if title else ""), failed, tail(said) or "工具报错")
    if t == "DynamicToolCall":
        return made("tool", item.get("tool") or item.get("name") or "", bad, "工具报错")
    if t == "WebSearch" or item.get("kind") == "web.search":
        a = item.get("action") or {}
        return made("web", item.get("query") or a.get("query") or "、".join(a.get("queries") or []) or a.get("url") or a.get("pattern") or "")
    if item.get("kind") == "image_gen.generation":
        return made("draw", item.get("revisedPrompt") or os.path.basename(item.get("savedPath") or ""), bad or item.get("failure"), "没有画成")
    if t == "ImageView":
        return made("image", short(item.get("path") or "", cwd))
    if t == "SubAgentActivity" and item.get("kind") == "started":
        return made("agent", os.path.basename(item.get("agent_path") or ""))
    if t == "ContextCompaction":
        return made("compact", "对话太长，Codex 整理了前面的内容")
    return None


def total(turn):
    """一轮的小结。改了几个文件按文件名去重，没改成的不算。"""
    s = turn["steps"]
    return {"at": turn["at"], "ask": cut(plain(turn["ask"]), 80), "count": len(s), "files": len({f["name"] for x in s if not x["failed"] for f in x.get("files", ())}),
            "failed": sum(x["failed"] for x in s), "secs": round(turn["ms"] / 1000), "stopped": turn["stopped"]}


def words(t):
    """小结写成一句话，导出时用；页面上的说法和它一致。"""
    out = [f"做了 {t['count']} 步"] if t["count"] else []
    out += [f"改了 {t['files']} 个文件"] if t["files"] else []
    out += [f"{t['failed']} 步没成功"] if t["failed"] else []
    out += ["中途停止"] if t["stopped"] else []
    if out and t["secs"]:
        m, s = divmod(t["secs"], 60)
        out.append("用时 " + (f"{m // 60} 小时 {m % 60} 分" if m >= 60 else f"{m} 分 {s} 秒" if m else f"{s} 秒"))
    return "，".join(out)
