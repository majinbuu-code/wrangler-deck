"""Antigravity 今日用量测试：只用临时的假数据库。运行：python3 tests/test_antigravity_usage.py"""
import os, sqlite3, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import setup_path
import antigravity as G, antigravity_usage as U


def vi(n):
    out = b""
    while n > 127: out += bytes([n & 127 | 128]); n >>= 7
    return out + bytes([n])
def f(k, v): return vi(k << 3) + vi(v) if isinstance(v, int) else vi(k << 3 | 2) + vi(len(v)) + v
def gen(steps, inp=0, out=0, cached=0, write=0, rid=b"", packed=True):
    u = f(2, inp) + f(3, out) + f(4, write) + f(5, cached) + (f(11, rid) if rid else b"")
    return f(1, f(1, b"SECRET") + (f(4, u) if inp or out or cached else b"")) + (f(2, b"".join(map(vi, steps))) if packed else b"".join(f(2, s) for s in steps))


class Usage(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.root = Path(t.name)
        p = mock.patch.object(G, "DATA", self.root); p.start(); self.addCleanup(p.stop); self.now = int(time.time()); self.old = self.now - 86400

    def db(self, name, steps, gens, folder="antigravity", keep=False):
        d = self.root / folder / "conversations"; d.mkdir(parents=True, exist_ok=True); c = sqlite3.connect(d / name); c.execute("pragma journal_mode=wal")
        c.execute("create table steps(idx integer, metadata blob)"); c.execute("create table gen_metadata(idx integer, data blob)")
        c.executemany("insert into steps values(?,?)", [(i, t and f(1, f(1, t))) for i, t in enumerate(steps)]); c.executemany("insert into gen_metadata values(?,?)", list(enumerate(gens))); c.commit()
        self.addCleanup(c.close) if keep else c.close()
        return d / name

    def check(self, *want, failed=0): self.assertEqual(U.today(), dict(zip(("input", "cached", "output", "requests"), want), failed=failed))

    def test_only_today_and_cache_included(self):
        self.db("a.db", [self.old, self.now, None, self.now], [gen([0], 9999, 9), gen([1], 100, 5, 1000, 10), gen([2, 3], 1, 2, packed=False), gen([1])]); self.check(1111, 1000, 7, 2)

    def test_open_file_and_both_folders(self):
        self.db("a.db", [self.now], [gen([0], 300, 1)], keep=True); self.db("空 格.db", [self.now], [gen([0], 4, 1)], "antigravity-cli"); self.check(304, 0, 2, 2)

    def test_copied_calls_count_once(self):
        for n in ("a.db", "b.db"): self.db(n, [self.now], [gen([0], 10, 1, rid=b"r1"), gen([0], 5, 1)])
        self.check(20, 0, 3, 3)

    def test_untouched_file_skipped(self):
        p = self.db("a.db", [self.now], [gen([0], 10, 1)]); os.utime(p, (self.old, self.old)); self.check(0, 0, 0, 0)

    def test_unreadable_is_reported(self):
        self.db("a.db", [self.now], [gen([0], 10, 1)]); self.db("b.db", [self.now], [b"\x0a\xff"]); self.db("c.db", [None], [gen([0], 7, 1)]); (self.root / "antigravity/conversations/d.db").write_text("坏的"); self.check(10, 0, 1, 1, failed=3)

    def test_no_data(self): self.check(0, 0, 0, 0)


if __name__ == "__main__":
    unittest.main()
