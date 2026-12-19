"""Bounded offline processors. No module is loaded from task data."""

from . import bounty, insight, opensource, research

MODULES = {"bounty": bounty, "opensource": opensource, "research": research, "insight": insight}
LABELS = {"bounty": "悬赏", "opensource": "开源", "research": "研究", "insight": "洞见"}
