"""Shared validation for untrusted data."""

import math
import unicodedata


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _text(value, name, limit):
    require(isinstance(value, str) and 0 < len(value.strip()) <= limit, f"{name} 需填写 1–{limit} 个字符")
    require(
        all(unicodedata.category(c) != "Cc" or c in "\t\n\r" for c in value),
        f"{name} 含控制字符",
    )
    value.encode("utf-8")
    return value


def string(value, name, limit=2000):
    return _text(value, name, limit).strip()


def text(value, name, limit=2000, *, byte_limit=None):
    value = _text(value, name, limit)
    if byte_limit is not None:
        require(len(value.encode("utf-8")) <= byte_limit, f"{name} 超出 {byte_limit} 字节")
    return value


def number(value, name, low=0, high=1_000_000_000):
    require(
        type(value) in (float, int) and low <= value <= high and math.isfinite(value),
        f"{name} 必须为 {low} 到 {high} 的有限数值",
    )
    return value


def integer(value, name, low, high):
    require(type(value) is int and low <= value <= high, f"{name} 必须为 {low} 到 {high} 的整数")
    return value


def keys(obj, required, optional=()):
    require(isinstance(obj, dict), "输入应为 JSON 对象")
    missing = set(required) - obj.keys()
    unknown = obj.keys() - set(required) - set(optional)
    require(not missing, "缺少字段 " + ", ".join(sorted(missing)))
    require(not unknown, "无法识别字段 " + ", ".join(sorted(unknown)))
