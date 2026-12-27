"""会话搜索测试：用临时记录，不读真实会话。运行：python3 tests/test_search.py"""
import json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import search as Q
import server as V

ID = "019a0000-0000-7000-8000-%012d"


def write(path, *texts):
    lines = [{"type": "session_meta", "payload": {"id": "x"}}]
    for i, t in enumerate(texts):
        lines.append({"timestamp": "2026-12-01T00:00:00Z", "type": "event_msg", "payload": {"type": "agent_message" if i % 2 else "user_message", "message": t}})
        lines.append({"type": "response_item", "payload": {"type": "function_call_output", "output": "工具输出里的暗号"}})
    Path(path).write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n")


def flat(hit): return "".join(t for t, _ in hit["text"])
def marked(hit): return [t for t, on in hit["text"] if on]


class Find(unittest.TestCase):
    items = {"a": [("user", "1", "怎么用 Python 写爬虫"), ("bot", "2", "先装 python，再看  (a+b)* 这行"), ("user", "3", "谢谢")],
             "b": [("user", "4", "x" * 300 + "\n\n端口 8123 被占用\n" + "y" * 300)]}

    def test_words(self):
        r = Q.find(self.items, "PYTHON"); self.assertEqual((r["sessions"], r["messages"]), (1, 2))
        self.assertEqual([h["i"] for h in r["results"][0]["hits"]], [1, 0]); self.assertEqual(marked(r["results"][0]["hits"][0]), ["python"])
        self.assertEqual(Q.find(self.items, "爬虫  python")["messages"], 1)
        self.assertEqual(Q.find(self.items, "爬虫 谢谢")["messages"], 0)

    def test_symbols_are_plain_text(self):
        self.assertEqual(Q.find(self.items, "(a+b)*")["messages"], 1)
        self.assertEqual(Q.find(self.items, ".*")["messages"], 0)

    def test_too_short(self):
        for q in ("", " ", "谢", "a "): self.assertEqual(Q.find(self.items, q)["results"], [])

    def test_excerpt(self):
        h = Q.find(self.items, "8123")["results"][0]["hits"][0]
        self.assertTrue(flat(h).startswith("…") and flat(h).endswith("…")); self.assertLess(len(flat(h)), 130)
        self.assertEqual(marked(h), ["8123"]); self.assertNotIn("\n", flat(h))

    def test_excerpt_drops_layout_marks(self):
        h = Q.find({"a": [("bot", "", "## 步骤\n1. 打开**端口**\n```bash\nnpm `run`\n```")]}, "端口")["results"][0]["hits"][0]
        self.assertEqual(flat(h), "步骤 1. 打开端口 npm run")
        self.assertEqual(marked(Q.find({"a": [("bot", "", "a **b** c")]}, "**b")["results"][0]["hits"][0]), ["**b"])

    def test_attached_context_is_dropped(self):
        for head in ("## My request:", "## My request for Codex:"):
            self.assertEqual(Q.S.clean_user("<in-app-browser-context a>\n状态\n</in-app-browser-context>\n\n%s\n帮我改" % head), "帮我改")
        self.assertEqual(Q.S.clean_user("这句\n## My request: 是我写的"), "这句\n## My request: 是我写的")

    def test_all_hits_of_one_session(self):
        items = {"a": [("user", "", f"苹果{i}") for i in range(9)], "b": [("user", "", "苹果")]}
        self.assertEqual([len(r["hits"]) for r in Q.find(items, "苹果")["results"]], [3, 1])
        r = Q.find(items, "苹果", "a")["results"]; self.assertEqual([(x["id"], len(x["hits"]), x["count"]) for x in r], [("a", 9, 9)])


class Reading(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.d = Path(t.name); self.paths = {}
        for i in range(6):
            f = self.d / f"rollout-{ID % i}.jsonl"; write(f, f"问题{i}", "共同的答案"); self.paths[ID % i] = str(f)
        self.index = Q.Index(lambda: (dict(self.paths), {}), workers=2)
        p = mock.patch.object(Q, "AGAIN", 0); p.start(); self.addCleanup(p.stop)

    def ask(self, q):
        self.index.refresh(); self.index.thread.join(20)
        return Q.codex(self.index, lambda: list(self.paths), q, poll=True)

    def test_reads_then_only_rereads_changes(self):
        before = {p: Path(p).read_bytes() for p in self.paths.values()}
        r = self.ask("共同的答案"); self.assertEqual((r["busy"], r["done"], r["total"], r["sessions"], r["failed"]), (False, 6, 6, 6, 0))
        self.assertEqual(self.ask("暗号")["messages"], 0)          # 不搜工具输出
        self.assertEqual(before, {p: Path(p).read_bytes() for p in before})
        write(self.paths[ID % 2], "新说的话"); r = self.ask("新说的话"); self.assertEqual((r["total"], r["sessions"]), (1, 1))
        self.assertEqual(self.ask("问题2")["sessions"], 0)
        gone = self.paths.pop(ID % 3); self.assertEqual(self.ask("问题3")["sessions"], 0); self.assertTrue(gone)

    def test_unreadable_session_is_reported_and_retried(self):
        os.chmod(self.paths[ID % 1], 0)
        r = self.ask("共同的答案"); self.assertEqual((r["sessions"], r["failed"]), (5, 1))
        os.chmod(self.paths[ID % 1], 0o600); r = self.ask("共同的答案"); self.assertEqual((r["sessions"], r["failed"]), (6, 0))

    def test_source_error_does_not_hang(self):
        self.index.source = mock.Mock(side_effect=OSError)
        with mock.patch("sys.stderr"): r = self.ask("什么")
        self.assertEqual((r["busy"], r["failed"]), (False, -1))


class Window(unittest.TestCase):
    def test_window(self):
        m = list(range(500)); w = lambda at=None, m=m: V.window(m, {"at": [at]} if at else {})
        self.assertEqual((w()[0], len(w()[1])), (300, 200)); self.assertEqual(w("250")[0], 190)
        self.assertEqual((w("10")[0], w("499")[0]), (0, 300)); self.assertEqual((w("900")[0], w("-3")[0], w("x")[0]), (300, 300, 300))
        self.assertEqual([m for m, most in w("250")[1] if most is None], [250]); self.assertEqual(w("1", [5, 6])[0], 0)


class Quit(unittest.TestCase):
    def test_readers_leave_with_the_server(self):
        code = ("import sys, time, os; sys.path.insert(0, %r); sys.dont_write_bytecode = True\nimport search as Q\nfrom concurrent.futures import ProcessPoolExecutor\n"
                "if __name__ == '__main__':\n    ex = ProcessPoolExecutor(2, initializer=Q.quit_with_parent)\n    print(*{ex.submit(os.getpid).result() for _ in range(3)}, flush=True)\n"
                "    [ex.submit(time.sleep, 60) for _ in range(2)]; time.sleep(.5); os._exit(0)\n") % os.path.dirname(os.path.abspath(Q.__file__))
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "main.py"; f.write_text(code)
            pids = [int(x) for x in subprocess.run([sys.executable, str(f)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30).stdout.split()]
        self.assertTrue(pids); end = time.time() + 8
        def alive(p):
            try: os.kill(p, 0); return True
            except ProcessLookupError: return False
        while any(map(alive, pids)) and time.time() < end: time.sleep(.1)
        self.assertFalse([p for p in pids if alive(p)])


if __name__ == "__main__":
    unittest.main()
