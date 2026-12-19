import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from idle_intelligence.reports import headline, highlighted
from idle_intelligence.scheduler import run
from idle_intelligence.worker import (
    STEP5,
    assist,
    exchange,
    model_request,
    parse_answer,
)
from tests.support import Case


class Worker(Case):
    def test_no_call_when_budget_is_zero_or_track_disabled(self):
        uid = self.checked()
        with patch("idle_intelligence.worker.call_step5") as caller:
            self.engine.policy = replace(self.policy, limits=dict(self.policy.limits, planned_tokens=0))
            with self.assertRaisesRegex(ValueError, "额度"):
                assist(self.engine, uid, "step-5", True)
            self.engine.policy = replace(self.policy, enabled=())
            with self.assertRaisesRegex(ValueError, "暂停"):
                assist(self.engine, uid, "step-5", True)
            caller.assert_not_called()

    def test_preview_sends_nothing_and_omits_private_history(self):
        uid = self.checked()
        self.engine.note(uid, "codex", "private-history-note")
        with patch("idle_intelligence.worker.call_step5") as caller:
            for name in ("neon", "helium", "step-5"):
                text = assist(self.engine, uid, name)
                self.assertNotIn("private-history-note", text)
                self.assertNotIn("origin", text)
                self.assertIn("baseline", text)
            with self.assertRaises(ValueError):
                assist(self.engine, uid, "neon", True)
            caller.assert_not_called()
        self.assertEqual(self.store.get(uid)["stage"], "review")

    def test_one_review_then_pi_regrades(self):
        uid = self.checked()
        with patch("idle_intelligence.worker.call_step5", return_value='{"verdict":"pass","note":"limited"}'):
            task = assist(self.engine, uid, "step-5", send=True)
        self.assertEqual(task["stage"], "decision")
        self.assertEqual(task["review"]["by"], "step-5")
        self.assertFalse(highlighted(task, self.policy))
        result = self.engine.decide(uid, "codex", "deliver", "quality", headline="new headline", value=1)
        self.assertFalse(highlighted(result, self.policy))
        self.assertEqual(headline(result), "new headline")

    def test_worker_cannot_review_itself(self):
        uid = self.ready({"track": "bounty", "title": "bounded local question"})
        run(self.engine)
        with patch(
            "idle_intelligence.worker.call_step5", return_value='{"summary":"draft","body":"analysis"}'
        ):
            task = assist(self.engine, uid, "step-5", True)
        self.assertEqual(task["stage"], "checking")
        self.engine.verify(uid, "peer", True, "independent replay")
        with self.assertRaises(ValueError):
            assist(self.engine, uid, "step-5")

    def test_bad_or_late_response_does_not_advance(self):
        uid = self.checked()
        with (
            patch("idle_intelligence.worker.call_step5", return_value='{"verdict":"pass","note":""}'),
            self.assertRaises(ValueError),
        ):
            assist(self.engine, uid, "step-5", True)

        async def late(*_):
            self.engine.note(uid, "owner", "additional context")
            return '{"verdict":"pass","note":"old opinion"}'

        with (
            patch("idle_intelligence.worker.call_step5", side_effect=late),
            self.assertRaisesRegex(ValueError, "更新"),
        ):
            assist(self.engine, uid, "step-5", True)
        self.assertEqual(self.store.get(uid)["stage"], "review")

    def test_reject_unexpected_response(self):
        for text in [
            "missing",
            "[]",
            '{"verdict":"pass","note":"a","note":"b"}',
            '{"verdict":"maybe","note":"ok"}',
            '{"verdict":"pass","note":"ok","exec":"tool"}',
        ]:
            with self.assertRaises(ValueError):
                parse_answer(text, "review")

    def test_exact_model_or_stop(self):
        opened = {"sessionId": "s", "models": {"availableModels": [{"modelId": STEP5}]}}
        self.assertEqual(model_request(opened)[1]["modelId"], STEP5)
        config = {"id": "model", "options": [{"options": [{"value": STEP5}]}]}
        self.assertEqual(model_request({"sessionId": "1", "configOptions": [config]})[1]["value"], STEP5)
        for bad in ("default", "step-5", STEP5 + "-other"):
            opened["models"]["availableModels"][0]["modelId"] = bad
            with self.assertRaises(ValueError):
                model_request(opened)

    def test_client_denies_permission_requests(self):
        writes = []
        request = {"method": "session/request_permission", "id": 99, "params": {}}
        process = SimpleNamespace(
            stdin=SimpleNamespace(write=writes.append, drain=AsyncMock()),
            stdout=SimpleNamespace(readline=AsyncMock(return_value=json.dumps(request).encode())),
        )
        with self.assertRaisesRegex(ValueError, "拒绝"):
            asyncio.run(exchange(process, ".", "test"))
        self.assertEqual(json.loads(writes[-1])["result"]["outcome"]["outcome"], "cancelled")

    def test_acp_chunks_and_stop_reason(self):
        frames = [
            {"id": 1, "result": {}},
            {"id": 2, "result": {"sessionId": "s", "models": {"availableModels": [{"modelId": STEP5}]}}},
            {"id": 3, "result": {}},
        ]
        frames.extend(
            {
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": part},
                    }
                },
            }
            for part in ("hello", " world")
        )
        frames.append({"id": 4, "result": {"stopReason": "end_turn"}})
        process = SimpleNamespace(
            stdin=SimpleNamespace(write=Mock(), drain=AsyncMock()),
            stdout=SimpleNamespace(
                readline=AsyncMock(side_effect=[json.dumps(frame).encode() for frame in frames])
            ),
        )
        self.assertEqual(asyncio.run(exchange(process, ".", "test")), "hello world")
