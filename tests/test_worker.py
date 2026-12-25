import asyncio
import json
import os
import sys
import textwrap
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from idle_intelligence.reports import headline, highlighted
from idle_intelligence.scheduler import run
from idle_intelligence.worker import (
    STEP5,
    assist,
    call_step5,
    exchange,
    model_request,
    parse_answer,
)
from tests.support import Case


class Worker(Case):
    def enable_send(self):
        self.engine.policy = replace(self.engine.policy, allow_send=True)

    def assert_fake_acp_failure(self, scenario, message):
        uid = self.checked()
        before = self.store.get(uid)
        self.engine.policy = replace(
            self.policy, allow_send=True, limits=dict(self.policy.limits, seconds=5)
        )
        script = self.base / "fake_dsh.py"
        script.write_text(
            textwrap.dedent(
                """\
                import os
                import time
                from pathlib import Path

                Path(os.environ["IDLE_TEST_LOG"]).write_text(os.getcwd(), encoding="utf-8")
                scenario = os.environ["IDLE_TEST_SCENARIO"]
                if scenario == "malformed":
                    print("not-json", flush=True)
                elif scenario == "deep_json":
                    print("[" * 100000 + "0" + "]" * 100000, flush=True)
                elif scenario == "timeout":
                    time.sleep(30)
                """
            ),
            encoding="utf-8",
        )
        log = self.base / "fake-dsh-cwd.txt"
        processes = []
        real_create = asyncio.create_subprocess_exec

        async def spawn(*args, **kwargs):
            process = await real_create(sys.executable, str(script), *args[1:], **kwargs)
            processes.append(process)
            return process

        with (
            patch.dict(os.environ, {"IDLE_TEST_SCENARIO": scenario, "IDLE_TEST_LOG": str(log)}),
            patch("idle_intelligence.worker.shutil.which", return_value="dsh"),
            patch("idle_intelligence.worker.asyncio.create_subprocess_exec", side_effect=spawn),
            self.assertRaisesRegex(ValueError, message),
        ):
            assist(self.engine, uid, "step-5", True, "sanitized example")
        after = self.store.get(uid)
        self.assertEqual((after["stage"], after["rev"]), (before["stage"], before["rev"]))
        self.assertEqual(len(processes), 1)
        self.assertIsNotNone(processes[0].returncode)
        self.assertFalse(Path(log.read_text(encoding="utf-8")).exists())

    def test_real_subprocess_eof_leaves_task_unchanged_and_cleans_temp(self):
        self.assert_fake_acp_failure("eof", "dsh 未完成响应")

    def test_real_subprocess_malformed_output_leaves_task_unchanged(self):
        self.assert_fake_acp_failure("malformed", "格式有变化")

    def test_real_subprocess_deep_json_leaves_task_unchanged(self):
        self.assert_fake_acp_failure("deep_json", "格式有变化")

    def test_real_subprocess_timeout_kills_process_and_cleans_temp(self):
        self.assert_fake_acp_failure("timeout", "超时")

    def test_no_call_when_budget_is_zero_or_track_disabled(self):
        uid = self.checked()
        with patch("idle_intelligence.worker.call_step5") as caller:
            self.engine.policy = replace(
                self.policy, allow_send=True, limits=dict(self.policy.limits, planned_tokens=0)
            )
            with self.assertRaisesRegex(ValueError, "额度"):
                assist(self.engine, uid, "step-5", True)
            self.engine.policy = replace(self.policy, allow_send=True, enabled=())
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

    def test_minimal_packet_never_includes_raw_content_or_falls_back(self):
        uid = self.checked()
        before = self.store.get(uid)
        self.enable_send()
        with patch("idle_intelligence.worker.call_step5") as caller:
            for worker in ("step-5", "gpt-6-luna"):
                text = assist(self.engine, uid, worker, excerpt="检查 1+1=2")
                self.assertEqual(json.loads(text.split("\n", 1)[1]), {"excerpt": "检查 1+1=2"})
                for invalid in (" ", "光" * 4001, "a" * 12000):
                    with self.assertRaises(ValueError):
                        assist(self.engine, uid, worker, excerpt=invalid)
            with self.assertRaisesRegex(ValueError, "手动"):
                assist(self.engine, uid, "gpt-6-luna", True, "public")
            with self.assertRaisesRegex(ValueError, "--excerpt"):
                assist(self.engine, uid, "step-5", True)
            caller.assert_not_called()
        self.assertEqual(self.store.get(uid), before)

    def test_minimal_work_packet_keeps_independence(self):
        uid = self.ready({"track": "insight", "title": "private title", "brief": "private material"})
        run(self.engine)
        preview = assist(self.engine, uid, "gpt-6-luna", excerpt="public example")
        self.assertNotIn("private", preview)
        self.engine.submit(uid, "gpt-6-luna", "example", "draft")
        self.engine.verify(uid, "peer", True, "separate notes")
        with self.assertRaisesRegex(ValueError, "不能审查"):
            assist(self.engine, uid, "gpt-6-luna", excerpt="public example")

    def test_changed_topic_during_model_call_rejects_answer(self):
        uid = self.checked()
        self.enable_send()
        before = self.store.get(uid)
        with (
            patch.object(self.engine.research, "active", side_effect=[(99, 2), (99, 4)]),
            patch("idle_intelligence.worker.call_step5", return_value='{"verdict":"pass","note":"limited"}'),
            self.assertRaisesRegex(ValueError, "所属课题已更新"),
        ):
            assist(self.engine, uid, "step-5", True, "example")
        self.assertEqual(self.store.get(uid), before)

    def test_one_review_then_pi_regrades(self):
        uid = self.checked()
        self.enable_send()
        with patch("idle_intelligence.worker.call_step5", return_value='{"verdict":"pass","note":"limited"}') as call:
            task = assist(self.engine, uid, "step-5", send=True, excerpt="example")
            self.assertEqual(json.loads(call.call_args.args[0].split("\n", 1)[1]), {"excerpt": "example"})
        self.assertEqual(task["stage"], "decision")
        self.assertEqual(task["review"]["by"], "step-5")
        self.assertFalse(highlighted(task, self.policy))
        self.research_evidence(uid, "step-5")
        result = self.engine.decide(uid, "codex", "deliver", "quality", headline="new headline", value=1)
        self.assertFalse(highlighted(result, self.policy))
        self.assertEqual(headline(result), "new headline")

    def test_worker_cannot_review_itself(self):
        uid = self.ready({"track": "bounty", "title": "bounded local question"})
        run(self.engine)
        self.enable_send()
        with patch(
            "idle_intelligence.worker.call_step5", return_value='{"summary":"draft","body":"analysis"}'
        ):
            task = assist(self.engine, uid, "step-5", True, "example")
        self.assertEqual(task["stage"], "checking")
        self.engine.verify(uid, "peer", True, "independent replay")
        with self.assertRaises(ValueError):
            assist(self.engine, uid, "step-5")

    def test_bad_or_late_response_does_not_advance(self):
        uid = self.checked()
        self.enable_send()
        with (
            patch("idle_intelligence.worker.call_step5", return_value='{"verdict":"pass","note":""}'),
            self.assertRaises(ValueError),
        ):
            assist(self.engine, uid, "step-5", True, "example")

        async def late(*_):
            self.engine.note(uid, "owner", "additional context")
            return '{"verdict":"pass","note":"old opinion"}'

        with (
            patch("idle_intelligence.worker.call_step5", side_effect=late),
            self.assertRaisesRegex(ValueError, "更新"),
        ):
            assist(self.engine, uid, "step-5", True, "example")
        self.assertEqual(self.store.get(uid)["stage"], "review")

    def test_send_is_disabled_by_default(self):
        uid = self.checked()
        with patch("idle_intelligence.worker.call_step5") as caller:
            with self.assertRaisesRegex(ValueError, "零工具"):
                assist(self.engine, uid, "step-5", True)
            caller.assert_not_called()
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

    def test_parse_answer_preserves_body_whitespace(self):
        summary, body = parse_answer(json.dumps({"summary": "s", "body": "  code\n\n"}), "working")
        self.assertEqual((summary, body), ("s", "  code\n\n"))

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

    def test_broken_stdin_does_not_mask_original_error(self):
        process = SimpleNamespace(
            stdin=SimpleNamespace(close=Mock(side_effect=BrokenPipeError)),
            wait=AsyncMock(return_value=0),
        )
        with (
            patch("idle_intelligence.worker.shutil.which", return_value="dsh"),
            patch("idle_intelligence.worker.asyncio.create_subprocess_exec", AsyncMock(return_value=process)),
            patch("idle_intelligence.worker.exchange", side_effect=ValueError("original failure")),
            self.assertRaisesRegex(ValueError, "original failure"),
        ):
            asyncio.run(call_step5("test", 1))
        process.wait.assert_awaited_once()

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

    def test_acp_server_error_message_is_preserved(self):
        frame = {"id": 1, "error": {"message": "default route unavailable\n" + "x" * 300}}
        process = SimpleNamespace(
            stdin=SimpleNamespace(write=Mock(), drain=AsyncMock()),
            stdout=SimpleNamespace(readline=AsyncMock(return_value=json.dumps(frame).encode())),
        )
        with self.assertRaises(ValueError) as caught:
            asyncio.run(exchange(process, ".", "test"))
        message = str(caught.exception)
        self.assertIn("default route unavailable", message)
        self.assertNotIn("x" * 251, message)
        self.assertLess(len(message), 350)

    def acp_frames(self, chunks=(), stop_reason="end_turn"):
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
                        "content": {"type": "text", "text": chunk},
                    }
                },
            }
            for chunk in chunks
        )
        frames.append({"id": 4, "result": {"stopReason": stop_reason}})
        return frames

    def fake_process(self, frames):
        return SimpleNamespace(
            stdin=SimpleNamespace(write=Mock(), drain=AsyncMock()),
            stdout=SimpleNamespace(
                readline=AsyncMock(side_effect=[json.dumps(frame).encode() for frame in frames])
            ),
        )

    def test_acp_rejects_tool_calls_and_unknown_requests(self):
        frames = self.acp_frames()
        frames.insert(3, {"method": "session/update", "params": {"update": {"sessionUpdate": "tool_call"}}})
        with self.assertRaisesRegex(ValueError, "工具调用"):
            asyncio.run(exchange(self.fake_process(frames), ".", "test"))

        request = {"method": "unknown/request", "id": 99}
        with self.assertRaisesRegex(ValueError, "模型请求了工具或权限"):
            asyncio.run(exchange(self.fake_process([request]), ".", "test"))

    def test_acp_rejects_oversized_response_and_bad_stop_reason(self):
        with self.assertRaisesRegex(ValueError, "超出上限"):
            asyncio.run(exchange(self.fake_process(self.acp_frames(["x" * 16001])), ".", "test"))
        with self.assertRaisesRegex(ValueError, "未正常完成"):
            asyncio.run(exchange(self.fake_process(self.acp_frames(stop_reason="cancelled")), ".", "test"))

    def test_call_step5_requires_dsh(self):
        with patch("idle_intelligence.worker.shutil.which", return_value=None):
            with self.assertRaisesRegex(ValueError, "未找到 dsh"):
                asyncio.run(call_step5("test", 1))
