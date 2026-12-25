"""Opt-in discovery from fixed public, read-only feeds. Never follow an item URL."""

import json
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from http.client import HTTPException
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from tracks.fields import integer, require

from .policy import RESEARCH_TOPIC

MAX_BYTES = 1_000_000
TEST_BOUNTY = re.compile(r"^\s*\[\s*(?:test|demo|mock)\s+bounty\s*\]", re.I)
EXCLUDE = re.compile(
    r"\b(?:elections?|trump|biden|senate|vot(?:ing|es?)|politic\w*|partisan|"
    r"president|congress|war|military|legislation|parliament|government|sanctions?|"
    r"democrat\w*|republican\w*)\b|选举|总统|政治|战争|议会",
    re.I,
)
TOPIC = re.compile(
    r"\b(?:AI|LLMs?|computing|robots?|robotics|software|models?|programming|"
    r"open source|data|learning|science|hardware|engineering|memory|research|productivity)\b",
    re.I,
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("公开源发生重定向，本轮跳过")


def endpoint(track, count, research_topic=RESEARCH_TOPIC, opensource_language="python"):
    if track == "insight":
        cutoff = int((datetime.now(UTC) - timedelta(days=7)).timestamp())
        return "https://hn.algolia.com/api/v1/search?" + urlencode(
            {"tags": "story", "numericFilters": f"created_at_i>{cutoff}", "hitsPerPage": 60}
        )
    if track == "research":
        return "https://api.openalex.org/works?" + urlencode(
            {
                "filter": (
                    f"title.search:{research_topic},to_publication_date:"
                    + datetime.now(UTC).date().isoformat()
                ),
                "sort": "publication_date:desc",
                "per_page": count,
                "select": "id,title,publication_date,doi,is_retracted",
            }
        )
    query = (
        'label:"bounty"' if track == "bounty" else f'label:"good first issue" language:{opensource_language}'
    )
    return "https://api.github.com/search/issues?" + urlencode(
        {
            "q": f"is:issue is:open no:assignee {query} archived:false",
            "per_page": min(20, count + 5) if track == "bounty" else count,
            "sort": "updated",
            "order": "desc",
        }
    )


def fetch(url):
    request = Request(url, headers={"User-Agent": "Idle-Intelligence/0.1", "Accept": "application/json"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=12) as response:
            data = response.read(MAX_BYTES + 1)
    except HTTPException as exc:
        raise ValueError("公开源读取不完整，本轮跳过") from exc
    require(len(data) <= MAX_BYTES, "源返回过大，请稍后重试")
    try:
        return json.loads(data.decode("utf-8"))
    except RecursionError as exc:
        raise ValueError("公开源 JSON 嵌套过深，本轮跳过") from exc
    except json.JSONDecodeError as exc:
        raise ValueError("公开源格式异常，未导入") from exc


def candidates(track, count, loader=fetch, **settings):
    integer(count, "候选数", 1, 10)
    payload = loader(endpoint(track, count, **settings))
    key = {"insight": "hits", "research": "results"}.get(track, "items")
    require(isinstance(payload, dict) and isinstance(payload.get(key), list), "公开源格式异常，未导入")
    result = []
    for item in payload[key]:
        if not isinstance(item, dict) or not isinstance(item.get("title"), str):
            continue
        title = " ".join(item["title"].split())
        if any(unicodedata.category(c) == "Cc" for c in title):
            continue
        if not title or (track == "bounty" and TEST_BOUNTY.search(title)):
            continue
        if track == "research":
            if item.get("is_retracted") is not False:
                continue
            source = item.get("doi") or item.get("id")
            brief = "先核实论文全文、数据和强基线，再设计小规模复现实验。"
        elif track == "insight":
            if (
                EXCLUDE.search(title)
                or not TOPIC.search(title)
                or not str(item.get("objectID", "")).isdigit()
            ):
                continue
            source = "https://news.ycombinator.com/item?id=" + str(item["objectID"])
            brief = "科技讨论线索。需核实非政治范围、原始材料与反例，讨论热度不能证明观点。"
        else:
            source = item.get("html_url")
            if item.get("pull_request") or item.get("state") != "open" or item.get("assignees"):
                continue
            brief = (
                "悬赏标签仅为线索。核对付款条件、额度、争议和实际认领情况。"
                if track == "bounty"
                else "先复现问题，核对贡献规范与是否已有人认领。"
            )
        if not isinstance(source, str) or len(source) > 1000:
            continue
        if any(c.isspace() or unicodedata.category(c) == "Cc" for c in source):
            continue
        try:
            parts = urlsplit(source)
        except ValueError:
            continue
        hosts = {"research": {"doi.org", "openalex.org"}, "insight": {"news.ycombinator.com"}}
        if parts.scheme != "https" or parts.netloc not in hosts.get(track, {"github.com"}):
            continue
        result.append({"title": title[:140], "track": track, "source": source, "brief": brief})
        if len(result) >= count:
            break
    return result
