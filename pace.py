"""额度节奏：照最近的速度，这份额度几点会用完。只做计算，不读写文件。

速度只看最近一段，不从头平均，因为中间常有停下来的时候。用本机真实记录比过，这样准得多。
5 小时额度看最近 30 分钟和 1 小时，取快的那个，突然用得很猛时能早点看出来；7 天额度看最近 1 天。
"""
import bisect
from datetime import datetime

HOUR, DAY = 3600, 86400
SAME = 1800             # 重置时间相差半小时以内，算同一个周期


def look_back(minutes):
    """按额度长短，返回看最近多久、周期开始多久后才下判断（秒）。"""
    return ((HOUR / 2, HOUR), 600) if minutes < 1440 else ((DAY,), DAY / 2)


def forecast(points, used, reset, minutes, now):
    """points 是 [(时间, 已用百分比, 重置时间)]，可以乱序。返回 {"elapsed", "out"}；周期没在走就返回 None。

    elapsed：这个周期的时间过了百分之几。out：照现在的速度几点用完；够用到重置就是 0，还看不出来是 None。
    """
    if not (used is not None and reset and minutes and reset > now):
        return None
    start = reset - minutes * 60
    got = {"elapsed": round(min(100, max(0, (now - start) / (reset - start) * 100)), 1), "out": None}
    spans, wait = look_back(minutes)
    seen = sorted((t, u) for t, u, r in points if abs(r - reset) < SAME and start - SAME <= t <= now)
    base = 0
    if seen and seen[0][1] > 2 and seen[0][0] - start > 600:
        start, base = seen[0]       # 半路才看到这个账号（比如刚换过来），之前用掉的不能算进速度
    if not seen or used >= 100 or used < 5 or now - start < wait:
        return got
    speed = 0
    for span in spans:
        i = bisect.bisect_right(seen, (now - span, float("inf")))
        before = max((u for _, u in seen[:i]), default=base)
        speed = max(speed, (used - before) / min(span, now - start))
    out = now + (100 - used) / speed if speed > 0 else reset
    got["out"] = round(out) if out < reset else 0
    return got


def highest(points, used, reset):
    """几个会话交错写记录时，同一个周期里的数字会小幅回落，以见过的最大值为准。"""
    return max((u for _, u, r in points if abs(r - reset) < SAME), default=used) if reset else used


def words(out, minutes):
    """给人看的一句话；看不出来时是空字。7 天的只说到哪一天，说得太细反而不准。"""
    if out is None:
        return ""
    return "照现在的速度，" + (f"约 {datetime.fromtimestamp(out).strftime('%H:%M' if minutes < 1440 else '%m-%d')} 用完" if out else "够用到重置")
