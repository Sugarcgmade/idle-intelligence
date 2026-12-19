"""A local editor. References remain unverified until a reviewer checks them."""

from ..fields import keys, require, string


def validate(data):
    keys(data, ("nonpolitical", "sources", "observation", "common", "mechanism", "boundary"))
    require(data["nonpolitical"] is True, "只接收已筛选的非政治选题")
    sources = data["sources"]
    require(isinstance(sources, list) and 2 <= len(sources) <= 12, "请提供 2–12 条来源")
    refs = set()
    for source in sources:
        keys(source, ("ref", "fact"))
        ref = string(source["ref"], "ref", 500).casefold().rstrip("/")
        require(ref not in refs, "来源重复，请补充独立证据")
        refs.add(ref)
        string(source["fact"], "fact", 1000)
    for key in ("observation", "common", "mechanism", "boundary"):
        string(data[key], key, 160)
    require(data["mechanism"].strip() != data["common"].strip(), "替代解释与通常解释重复")


def work(data):
    brief = "\n".join(data[k].strip() for k in ("observation", "mechanism", "boundary"))
    refs = "\n".join(f"- {s['ref']} · {s['fact']}" for s in data["sources"])
    body = (
        f"本地短文草稿\n\n{brief}\n\n常见解释\n\n{data['common']}\n\n待核对材料\n\n{refs}"
        "\n\n机制是假说。请核对原始材料、替代解释与反例，未自动发布。"
    )
    return {"summary": data["observation"], "body": body, "brief": brief}


def check(data, result):
    brief = result["brief"]
    if len(brief) > 240 or len(brief.splitlines()) != 3:
        return False, "请将观察、机制和失效条件各写一行，总长不超过 240 字符。"
    ok = all(s["ref"] in result["body"] and s["fact"] in result["body"] for s in data["sources"])
    return ok and data[
        "boundary"
    ].strip() in brief, "已核对材料与反例是否保留，只检查格式。来源、非政治范围和因果关系仍须独立审查。"
