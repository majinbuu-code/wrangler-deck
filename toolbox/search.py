"""搜索聊天内容。只读会话记录；读出来的文字只放在内存里，不写硬盘。

Codex 的原始记录很大（近 1 GB，多数是工具输出），第一次搜索时在后台读，读到哪就能搜到哪；
之后只重读有变化的会话。Antigravity 的文字很少，每次直接读。
"""
import multiprocessing, os, re, sys, threading, time
from concurrent.futures import ProcessPoolExecutor

import antigravity as G
import sessions as S

BEFORE, AFTER = 24, 90          # 摘录里，找到的词前后各留多少字
HITS, ALL_HITS, SESSIONS = 3, 300, 100
AGAIN = 10                      # 多少秒内不重复检查文件变化
_physical = {}


def quit_with_parent():
    """工具箱退出时，负责读文件的进程也跟着退出，不留在后台。"""
    parent = multiprocessing.parent_process()
    if parent:
        threading.Thread(target=lambda: (parent.join(), os._exit(0)), daemon=True).start()


def _begin(physical):
    quit_with_parent()
    _physical.update(physical)


def _read(path):
    """None 表示这次没读成，下次再试。"""
    try:
        return [(who, S.local(at), text) for who, at, text in S.pick(S.read_messages(path, _physical)[0])]
    except Exception as e:
        print("搜索时跳过一段会话", type(e).__name__, file=sys.stderr)
        return None


class Index:
    def __init__(self, source, workers=4):
        self.source, self.workers = source, workers     # source() → (会话号到路径，最近的在前；全部分段文件)
        self.lock, self.texts = threading.Lock(), {}    # 会话号 → (文件版本, 消息)
        self.thread, self.checked, self.total, self.done, self.failed = None, 0, 0, 0, 0

    def refresh(self):
        with self.lock:
            if self.thread and self.thread.is_alive() or time.monotonic() - self.checked < AGAIN and self.checked:
                return
            self.total = self.done = 0
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def _run(self):
        try:
            paths, physical = self.source()
            todo = {}
            for sid, path in paths.items():
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                key = (path, st.st_size, st.st_mtime_ns)
                if self.texts.get(sid, (None,))[0] != key:
                    todo[sid] = key
            with self.lock:
                self.texts = {k: v for k, v in self.texts.items() if k in paths}
                self.total = len(todo)
            failed = 0
            for sid, msgs in self._read_all(todo, physical):
                with self.lock:
                    if msgs is None:
                        failed += 1
                    else:
                        self.texts[sid] = (todo[sid], msgs)
                    self.done += 1
            self.failed = failed
        except Exception as e:
            self.failed = -1
            print("搜索准备失败", type(e).__name__, file=sys.stderr)
        finally:
            self.checked = time.monotonic()

    def _read_all(self, todo, physical):
        if len(todo) < 4:  # 只有一两段有变化时，不值得开新进程
            _physical.update(physical)
            for sid, key in todo.items():
                yield sid, _read(key[0])
            return
        with ProcessPoolExecutor(self.workers, initializer=_begin, initargs=(physical,)) as ex:
            yield from zip(todo, ex.map(_read, [k[0] for k in todo.values()]))

    def state(self):
        with self.lock:
            busy = bool(self.thread and self.thread.is_alive())
            return {"busy": busy, "total": self.total, "done": self.done, "failed": self.failed}

    def items(self):
        with self.lock:
            return {k: v[1] for k, v in self.texts.items()}


def words(q):
    return list(dict.fromkeys(q[:200].lower().split()))[:8]


def excerpt(text, pats):
    """返回 [[文字, 是不是要找的词], …]"""
    first = min(m.start() for p in pats if (m := p.search(text)))
    a, b = max(0, first - BEFORE), min(len(text), first + AFTER)
    part = text[a:b]
    if not any(c in p.pattern for p in pats for c in "*#`"):   # 去掉排版符号，除非找的就是它们
        part = re.sub(r"```\w*|\*\*|`|^#{1,6} ", "", part, flags=re.M)
    part = ("…" if a else "") + re.sub(r"\s+", " ", part).strip() + ("…" if b < len(text) else "")
    out, at = [], 0
    for m in re.finditer("|".join(sorted((p.pattern for p in pats), key=len, reverse=True)), part, re.I):
        out += [[part[at:m.start()], False], [m[0], True]]
        at = m.end()
    return [x for x in out + [[part[at:], False]] if x[0]]


def find(items, q, only=None):
    """一条消息里要同时出现所有的词。items：会话号 → [(谁, 时间, 文字)]"""
    # 几个词之间用空格隔开；词本身按原文找，不当成表达式
    pats = [re.compile(re.escape(w), re.I) for w in words(q)]
    if not pats or len("".join(q.split())) < 2:
        return {"results": [], "sessions": 0, "messages": 0}
    out, n = [], 0
    for sid, msgs in items.items():
        if only and sid != only:
            continue
        found = [i for i, m in enumerate(msgs) if all(p.search(m[2]) for p in pats)]
        if found:
            n += len(found)
            # 最近说的排在前面
            show = found[::-1][:ALL_HITS if only else HITS]
            out.append({"id": sid, "count": len(found), "last": msgs[found[-1]][1],
                        "hits": [{"i": i, "who": msgs[i][0], "at": msgs[i][1], "text": excerpt(msgs[i][2], pats)} for i in show]})
    return {"results": out, "sessions": len(out), "messages": n}


def antigravity(q, only=None):
    items, failed = {}, 0
    if len("".join(q.split())) >= 2:
        for sid, r in sorted(G.rows().items(), key=lambda x: -G.updated(x[1])):
            if not r["parent"]:
                try:
                    items[sid] = [(m["who"], m["at"], m["text"]) for m in G.session(sid)["messages"]]
                except Exception:
                    failed += 1
    return {**cut(find(items, q, only)), "busy": False, "total": 0, "done": 0, "failed": failed}


def codex(index, order, q, only=None, poll=False):
    if not poll:
        index.refresh()
    state, items = index.state(), index.items()   # 先看进度再取文字，不会漏掉最后读完的几段
    return {**cut(find({k: items[k] for k in order() if k in items}, q, only)), **state}


def cut(r):
    return {**r, "results": r["results"][:SESSIONS]}
