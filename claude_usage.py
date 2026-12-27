"""Claude Code 在这台电脑上的用量：只读会话记录里的数字，不读聊天内容。

一次调用会按内容分成好几行，每行都带着同一份用量；复制会话时还会再抄一遍。所以按消息编号去重。
"""
import json, os, threading
from datetime import datetime
from pathlib import Path

import accounts as A

_lock, _files = threading.Lock(), {}    # 文件 → (版本, {消息编号: 用量}, 项目)


def root(): return Path(os.environ.get("CLAUDE_CONFIG_DIR") or A.HOME / ".claude") / "projects"


def seconds(ts): return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def read(path):
    """{消息编号: [时间, 模型, 输入, 命中, 写入, 输出, 其中 1 小时档写入, 首字, 生成时间]}，和会话开始时的文件夹。

    时间是推算的：起点是发出请求那一行，首字是第一段思考写完的时刻减去它记下的思考时长，结束是最后一段写完的时刻。
    """
    out, cwd, sent, times = {}, "", {}, {}
    with open(path, "rb") as f:
        for line in f:
            if not cwd and b'"cwd"' in line:
                try:
                    cwd = json.loads(line).get("cwd") or ""
                except (ValueError, AttributeError):
                    pass
            if b'"api-request"' in line[:200]:
                try:
                    d = json.loads(line)
                    sent[d["id"]] = seconds(d["timestamp"])
                except (ValueError, KeyError, TypeError, AttributeError):
                    pass
                continue
            if b'"usage"' not in line or b'"assistant"' not in line:
                continue
            try:
                d = json.loads(line)
                if d.get("type") != "assistant":
                    continue
                m = d["message"]
                u, key, name = m["usage"], m["id"], m["model"]
                hit, write = u.get("cache_read_input_tokens") or 0, u.get("cache_creation_input_tokens") or 0
                hour = min(write, (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)
                use = [(u.get("input_tokens") or 0) + hit + write, hit, write, u.get("output_tokens") or 0, hour]
                at = seconds(d["timestamp"])
            except (ValueError, KeyError, TypeError, AttributeError):
                continue    # 写到一半的行，或不是模型调用
            if name == "<synthetic>" or not any(use):
                continue    # 本机生成的提示，没有调用模型
            if u.get("speed") == "fast":
                name += "-fast"
            if key not in times:
                think, begin = d.get("thinkingDurationMs"), sent.get(d.get("requestRef"))
                times[key] = [begin, at - think / 1000 if think and not d.get("apiBlockIndex") else None, at]
            times[key][2] = max(times[key][2], at)
            old = out.get(key)
            out[key] = [old[0], old[1], *map(max, old[2:], use)] if old else [at, name, *use]
    for key, c in out.items():
        begin, first, end = times[key]
        c += [first - begin, end - first] if begin and first and begin < first < end else [None, None]
    return out, cwd


def project(cwd):
    return "未归类" if not cwd else "Home" if cwd == str(A.HOME) else os.path.basename(cwd.rstrip("/")) or "未归类"


def calls(start):
    """从 start 开始的调用（格式见 stats.gather）、没读出来的文件数、现存最早的日期。"""
    out, seen, failed, first = [], set(), 0, None
    with _lock:
        now = {}
        for path in root().glob("**/*.jsonl"):
            try:
                st = path.stat()
                key = (st.st_size, st.st_mtime_ns)
                old = _files.get(path)
                now[path] = old if old and old[0] == key else (key, *read(path), st.st_birthtime)
            except OSError:
                failed += 1
        _files.clear()
        _files.update(now)
        files = sorted(now.values(), key=lambda x: x[3])   # 复制出来的会话较新，算在原来的会话上
    for _, found, cwd, _ in files:
        for key, (at, name, inp, hit, write, made, hour, wait, spent) in found.items():
            if key in seen:
                continue
            seen.add(key)
            first = min(first or at, at)
            if at >= start:
                out.append({"at": at, "model": name, "input": inp, "cached": hit, "write": write, "hour": hour, "output": made, "wait": wait, "spent": spent, "project": project(cwd)})
    return out, failed, datetime.fromtimestamp(first).strftime("%Y-%m-%d") if first else None
