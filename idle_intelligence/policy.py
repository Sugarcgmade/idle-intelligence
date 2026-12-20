"""Explicit local limits. Do not infer paid model availability."""

import hashlib
import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from tracks import MODULES
from tracks.fields import integer, keys, number, require, string

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HOME = ROOT / "workspace"


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(data):
    return hashlib.sha256(encode(data).encode()).hexdigest()


def actor(name):
    value = string(name, "署名", 64).casefold()
    require(all(c.isalnum() or c in "-_." for c in value), "署名只能含文字、数字、点、短横或下划线")
    return value


@dataclass(frozen=True)
class Policy:
    limits: dict
    leaders: tuple
    highlight: int
    enabled: tuple
    weights: dict
    workers: tuple
    allow_send: bool
    discovery: dict

    @classmethod
    def load(cls, path=ROOT / "config" / "policy.toml"):
        with path.open("rb") as stream:
            cfg = tomllib.load(stream)
        keys(cfg, ("limits", "lead", "tracks", "roles"), ("discovery",))
        limits, lead, tracks, roles = (cfg[x] for x in ("limits", "lead", "tracks", "roles"))
        limits.setdefault("min_available_memory_mb", 1024)
        ranges = {
            "batch": (1, 100),
            "seconds": (1, 1800),
            "workspace_mb": (1, 10240),
            "min_available_memory_mb": (0, 1048576),
            "min_free_mb": (0, 1048576),
            "max_input_kb": (1, 512),
            "max_attention_minutes": (0, 1440),
            "planned_tokens": (0, 1000000),
            "extra_cost": (0, 0),
            "parallelism": (1, 1),
        }
        keys(limits, ranges)
        for name, bounds in ranges.items():
            integer(limits[name], name, *bounds)
        keys(lead, ("identities", "highlight_value"))
        keys(roles, ("workers",), ("allow_send",))
        allow_send = roles.get("allow_send", False)
        require(type(allow_send) is bool, "allow_send 需为 true 或 false")
        keys(tracks, ("enabled", "weights"))
        for group in [lead["identities"], roles["workers"], tracks["enabled"]]:
            require(
                isinstance(group, list) and all(isinstance(i, str) for i in group), "角色和方向需使用文本列表"
            )
            require(len(group) == len(set(group)), "角色和方向列表不能重复")
        leaders = tuple(map(actor, lead["identities"]))
        workers = tuple(map(actor, roles["workers"]))
        require(len(leaders) == len(set(leaders)), "PI 署名不能重复")
        require(len(workers) == len(set(workers)), "交接角色不能重复")
        require(
            leaders and not set(leaders).intersection((*workers, "python", "system")),
            "PI 必须独立于执行模型和系统",
        )
        enabled = tuple(tracks["enabled"])
        require(set(enabled) <= MODULES.keys(), "enabled 含未知业务线")
        keys(tracks["weights"], MODULES)
        for track, weight in tracks["weights"].items():
            number(weight, track, 0.01, 10)
        discovery = cfg.get("discovery", {})
        keys(discovery, (), ("research_topic", "opensource_language"))
        for name in ("research_topic", "opensource_language"):
            if name in discovery:
                term = string(discovery[name], name, 120)
                require(re.fullmatch(r"[\w.+# -]+", term), f"{name} 请使用简单的公开检索词")
                discovery[name] = term
        return cls(
            limits,
            leaders,
            integer(lead["highlight_value"], "highlight_value", 1, 5),
            enabled,
            tracks["weights"],
            workers,
            allow_send,
            discovery,
        )

    def leader(self, name):
        identity = actor(name)
        require(identity in self.leaders, "此署名没有 PI 权限，请留在队列等待负责人")
        return identity

    @property
    def max_bytes(self):
        return self.limits["max_input_kb"] * 1024

    def score(self, task):
        # Expected value discounted for scarce attention and estimated model effort.
        priority = task["value"] * task["chance"] * self.weights[task["track"]]
        return priority / (1 + task["attention"] / 5 + task["tokens"] / 4000)

    def fits(self, task, tokens, attention):
        return task["track"] in self.enabled and task["tokens"] <= tokens and task["attention"] <= attention
