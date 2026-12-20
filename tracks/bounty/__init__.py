"""Expected compensation after fees and time, never booked as realized income."""

import unicodedata
from datetime import date
from decimal import Decimal
from urllib.parse import urlsplit

from ..fields import keys, number, require, string

FIELDS = ("reward", "fee_rate", "hours", "hourly_value", "probability")
NOTES = ("terms", "eligibility", "deadline", "payment", "competition", "revisit")
LABELS = ("验收条件", "资格", "截止时间", "付款依据", "竞争证据", "重新评估条件")


def validate(data):
    if isinstance(data, dict) and data.get("mode") == "screen":
        keys(data, ("mode", "as_of", "currency", "reward", "status", "refs", *NOTES))
        number(data["reward"], "reward", 0.01)
        currency = string(data["currency"], "currency", 3)
        require(
            len(currency) == 3 and currency.isascii() and currency.isalpha() and currency.isupper(),
            "请填写三位大写币种代码，如 USD",
        )
        require(data["status"] in ("unverified", "conflict", "documented"), "请标注付款证据状态")
        date.fromisoformat(string(data["as_of"], "as_of", 10))
        for field in NOTES:
            string(data[field], field)
        refs = data["refs"]
        require(isinstance(refs, list) and 2 <= len(refs) <= 12, "请附 2 至 12 条来源")
        for ref in refs:
            require(
                isinstance(ref, str)
                and not any(c.isspace() or unicodedata.category(c) == "Cc" for c in ref),
                "来源需为无空白的公开 HTTPS 链接",
            )
            try:
                parts = urlsplit(string(ref, "ref", 1000))
                parts.port
            except ValueError as exc:
                raise ValueError("来源链接或端口无效") from exc
            require(
                parts.scheme == "https" and parts.hostname and parts.username is None,
                "来源需为公开 HTTPS 链接",
            )
        require(len(set(ref.strip().rstrip("/") for ref in refs)) == len(refs), "来源重复")
        return
    keys(data, [*FIELDS, "terms"])
    number(data["reward"], "reward", 0.01)
    number(data["hours"], "hours", 0.01, 10000)
    number(data["hourly_value"], "hourly_value", 0.01, 1000000)
    number(data["fee_rate"], "fee_rate", 0, 0.9999)
    number(data["probability"], "probability", 0, 1)
    string(data["terms"], "terms")


def work(data):
    if data.get("mode") == "screen":
        advice = {
            "unverified": "暂缓，付款条件待核实",
            "conflict": "暂缓，付款说法冲突",
            "documented": "可进一步评估工时，仍需核实收款条件",
        }[data["status"]]
        summary = f"{data['currency']} {data['reward']} 挂牌 · {advice}"
        sections = [f"{label}\n\n{data[key]}" for label, key in zip(LABELS, NOTES, strict=True)]
        body = "\n\n".join(
            [
                f"核对日 {data['as_of']}",
                *sections,
                "来源",
                "\n".join(data["refs"]),
                "挂牌金额不等于到账。未估计成功率或净收益，未认领、未提交。",
            ]
        )
        return dict(summary=summary, body=body, status=data["status"])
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

    if data.get("mode") == "screen":
        values = [data[k] for k in NOTES] + data["refs"] + [data["as_of"]]
        ok = (
            result["status"] == data["status"]
            and all(x in result["body"] for x in values)
            and f"{data['currency']} {data['reward']} " in result["summary"]
            and ("暂缓" in result["summary"]) == (data["status"] != "documented")
            and "balance" not in result
        )
        return ok, "已核对原币种、日期、条款与证据是否完整保留。程序不确认付款承诺，需独立核实原文。"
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
