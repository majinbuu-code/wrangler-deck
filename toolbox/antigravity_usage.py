"""Antigravity 今天在这台电脑上的用量：只读，不读聊天内容。

每次调用模型，会话库的 gen_metadata 里有一条记录，时间在它对应的步骤里。
字段编号来自官方程序自带的定义：
  CortexStepGeneratorMetadata: 1 chat_model, 2 step_indices    ChatModelMetadata: 4 usage, 11 首字时间, 12 生成时长, 19 模型, 21 模型显示名
  ModelUsageStats: 2 输入, 3 输出, 4 写缓存, 5 读缓存, 11 response_id    CortexStepMetadata: 1 created_at
"""
import sqlite3
from contextlib import closing
from datetime import datetime
from urllib.parse import quote

import antigravity as G


def varint(b, i):
    n = shift = 0
    while True:
        x = b[i]
        i += 1
        n |= (x & 127) << shift
        if x < 128:
            return n, i
        shift += 7
        if shift > 63:
            raise ValueError("数字太长")


def fields(b):
    """拆开一层 protobuf：[(编号, 值)]。"""
    i, out = 0, []
    while i < len(b):
        key, i = varint(b, i)
        kind = key & 7
        if kind == 0:
            v, i = varint(b, i)
        else:
            if kind == 2:
                n, i = varint(b, i)
            elif kind in (1, 5):
                n = 8 if kind == 1 else 4
            else:
                raise ValueError("看不懂的记录")
            v, i = b[i:i + n], i + n
            if i > len(b):
                raise ValueError("记录不完整")
        out.append((key >> 3, v))
    return out


def first(b, *path):
    """按编号一层层往里取，没有就返回 None。"""
    for f in path:
        b = next((v for k, v in fields(b) if k == f), None) if isinstance(b, bytes) else None
    return b


def indices(b):
    for k, v in fields(b):
        if k == 2 and isinstance(v, int):
            yield v
        elif k == 2:
            i = 0
            while i < len(v):
                n, i = varint(v, i)
                yield n


def duration(b):
    if b is None:
        return None
    d = dict(fields(b))
    return d.get(1, 0) + d.get(2, 0) / 1e9


def calls(path):
    """一个会话文件里的每次调用。wait 是首字时间，spent 是生成时长，单位秒。"""
    # 没有 -wal 说明没人在写，可以按静态文件读
    mode = "mode=ro" if path.with_name(path.name + "-wal").exists() else "immutable=1"
    with closing(sqlite3.connect(f"file:{quote(str(path))}?{mode}", uri=True, timeout=3)) as c:
        at = {i: first(m, 1, 1) for i, m in c.execute("select idx, metadata from steps") if m}
        for i, data in c.execute("select idx, data from gen_metadata"):
            usage = first(data, 1, 4)
            if not usage:
                continue  # 被取消或失败的调用，没有用量
            u = dict(fields(usage))
            cached = u.get(5, 0)
            new, out = u.get(2, 0) + u.get(4, 0), u.get(3, 0)
            if not new + cached + out:
                continue
            when = next((at[s] for s in indices(data) if at.get(s)), None)
            if when is None:
                raise ValueError("没有时间")
            name = first(data, 1, 21) or first(data, 1, 19) or b""
            yield {"at": when, "key": u.get(11) or (path.name, i), "model": name.decode("utf-8", "replace") or "未知", "input": new + cached, "cached": cached, "write": u.get(4, 0), "output": out,
                   "wait": duration(first(data, 1, 11)), "spent": duration(first(data, 1, 12))}


def collect(start):
    """从 start 开始的所有调用，和没读出来的文件数。"""
    out, seen, failed = [], set(), 0
    for folder, _ in G.SOURCES:
        for path in sorted((G.DATA / folder / "conversations").glob("*.db")):
            try:
                files = [p for p in (path, path.with_name(path.name + "-wal")) if p.exists()]
                if max(p.stat().st_mtime for p in files) < start:
                    continue  # 这段时间没动过
                found = [c for c in calls(path) if c["at"] >= start]
            except (sqlite3.Error, OSError, ValueError, IndexError, TypeError):
                failed += 1
                continue
            for c in found:
                key = c.pop("key")
                if key not in seen:
                    seen.add(key)
                    out.append(c)
    return out, failed


def today():
    found, failed = collect(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    return {**{k: sum(c[k] for c in found) for k in ("input", "cached", "output")}, "requests": len(found), "failed": failed}
