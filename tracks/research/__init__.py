"""Paired differences and an exact two-sided sign test, excluding ties."""

from fractions import Fraction
from math import comb, fsum
from statistics import median

from ..fields import keys, number, require, string


def validate(data):
    keys(data, ("metric", "scope", "higher_is_better", "baseline", "candidate"))
    string(data["metric"], "metric", 100)
    string(data["scope"], "scope")
    require(type(data["higher_is_better"]) is bool, "higher_is_better 需为 true 或 false")
    a, b = data["baseline"], data["candidate"]
    require(
        isinstance(a, list) and isinstance(b, list) and 1 <= len(a) == len(b) <= 1000,
        "两组须有相同的 1–1000 个配对值",
    )
    for x in a + b:
        number(x, "measurement", -1e12, 1e12)


def work(data):
    sign = 1 if data["higher_is_better"] else -1
    diff = [sign * (b - a) for a, b in zip(data["baseline"], data["candidate"], strict=True)]
    wins, losses = sum(x > 0 for x in diff), sum(x < 0 for x in diff)
    n = wins + losses
    tail = sum(comb(n, i) for i in range(min(wins, losses) + 1))
    p = min(1, 2 * tail / 2**n) if n else None
    mean = fsum(diff) / len(diff)
    summary = f"{wins} 胜 / {len(diff) - n} 平 / {losses} 负，平均改善 {mean:+.6g}"
    p_text = f"{p:.6g}" if p is not None else "无非平局，未定义"
    direction = "越高越好" if sign == 1 else "越低越好"
    body = (
        f"{data['metric']}，{direction}。正差表示改善。中位改善 {median(diff):+.6g}。\n\n"
        f"双侧精确符号检验 p = {p_text}，非平局 n = {n}。"
        "要求各对独立，零假设下正负等概率。不能据此断言跨场景有效。\n\n"
        f"样本边界：{data['scope']}\n\n逐对改善量\n\n" + ", ".join(f"{x:+.6g}" for x in diff)
    )
    return dict(summary=summary, body=body, wins=wins, losses=losses, p=p, mean=mean, median=median(diff))


def check(data, result):
    from math import isclose

    pairs = list(zip(data["baseline"], data["candidate"], strict=True))
    better = sum(b > a for a, b in pairs)
    worse = sum(b < a for a, b in pairs)
    if not data["higher_is_better"]:
        better, worse = worse, better
    n = better + worse
    # Recompute the binomial tail by recurrence, independent of math.comb.
    term = total = 1
    for k in range(1, min(better, worse) + 1):
        term = term * (n - k + 1) // k
        total += term
    expected = float(min(1, Fraction(2 * total, 2**n))) if n else None
    diffs = sorted((b - a if data["higher_is_better"] else a - b) for a, b in pairs)
    size = len(diffs)
    mid = (diffs[(size - 1) // 2] + diffs[size // 2]) / 2
    ok = (better, worse, expected, mid) == (result["wins"], result["losses"], result["p"], result["median"])
    return ok and isclose(
        fsum(diffs) / size, result["mean"]
    ), "按原始配对值重计胜负和中位数，用递推式复算双侧概率。"
