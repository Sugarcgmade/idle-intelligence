"""Expected compensation after fees and time, never booked as realized income."""

from decimal import Decimal

from ..fields import keys, number, string

FIELDS = ("reward", "fee_rate", "hours", "hourly_value", "probability")


def validate(data):
    keys(data, [*FIELDS, "terms"])
    number(data["reward"], "reward", 0.01)
    number(data["hours"], "hours", 0.01, 10000)
    number(data["hourly_value"], "hourly_value", 0.01, 1000000)
    number(data["fee_rate"], "fee_rate", 0, 0.9999)
    number(data["probability"], "probability", 0, 1)
    string(data["terms"], "terms")


def work(data):
    reward, fee, hours, rate, chance = (Decimal(str(data[k])) for k in FIELDS)
    after_fee = reward * (1 - fee)
    cost = hours * rate
    balance = after_fee * chance - cost
    threshold = cost / after_fee
    limit = chance * after_fee / rate
    summary = f"预计净收益 ¥{balance:.2f}，保本概率 {threshold:.1%}"
    body = (
        f"成功到手 ¥{after_fee:.2f} × 估计收款概率 {chance:.1%} − 时间价值 ¥{cost:.2f}。\n\n"
        f"按当前概率最多投入 {limit:.2f} 小时。"
        + ("即使成功也不保本。" if threshold > 1 else "请先核实是否有人已认领。")
        + f"\n\n条款记录\n\n{data['terms']}\n\n仅用于筛选。尚未接单，未计入到账。"
    )
    return {
        "summary": summary,
        "body": body,
        "balance": str(balance),
        "threshold": str(threshold),
        "hours_limit": str(limit),
    }


def check(data, result):
    from math import isclose

    r, f, h, v, p = (data[k] for k in FIELDS)
    net = r - r * f
    tests = [
        (float(result["balance"]) + h * v, net * p),
        (float(result["threshold"]) * net, h * v),
        (float(result["hours_limit"]) * v, net * p),
    ]
    return all(
        isclose(a, b, rel_tol=1e-8, abs_tol=1e-5) for a, b in tests
    ), "反算净值、保本概率和工时上限，概率与付款条件待核实。"
