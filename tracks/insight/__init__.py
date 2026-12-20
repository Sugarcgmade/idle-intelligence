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
    cleaned = {key: string(data[key], key, 160) for key in ("observation", "common", "mechanism", "boundary")}
    for key in ("observation", "mechanism", "boundary"):
        require(len(cleaned[key].splitlines()) == 1, "观察、机制和失效条件各须为一行")
    require(
        sum(len(cleaned[key]) for key in ("observation", "mechanism", "boundary")) + 2 <= 240,
        "观察、机制和失效条件三行合计不得超过 240 字符",
    )
    require(cleaned["mechanism"] != cleaned["common"], "替代解释与通常解释重复")


def work(data):
    brief = "\n".join(data[k].strip() for k in ("observation", "mechanism", "boundary"))
    refs = "\n".join(f"- {s['ref']} · {s['fact']}" for s in data["sources"])
    body = (
        f"本地短文草稿\n\n{brief}\n\n常见解释\n\n{data['common']}\n\n来源与摘记\n\n{refs}"
        "\n\n机制是假说。原始材料、替代解释与反例的核查结论见独立审查。未自动发布。"
    )
    return {"summary": data["observation"].strip(), "body": body, "brief": brief}


def check(data, result):
    brief = result["brief"]
    if len(brief) > 240 or len(brief.splitlines()) != 3:
        return False, "请将观察、机制和失效条件各写一行，总长不超过 240 字符。"
    ok = all(s["ref"] in result["body"] and s["fact"] in result["body"] for s in data["sources"])
    lines = [data[k].strip() for k in ("observation", "mechanism", "boundary")]
    ok = ok and brief.splitlines() == lines and brief in result["body"] and data["common"] in result["body"]
    return ok, "比对三句草稿、通常解释与来源摘记。只检查内容保留，事实、非政治范围和因果关系仍须独立审查。"
