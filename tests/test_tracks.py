import itertools
import json
import math
from http.client import BadStatusLine, IncompleteRead
from unittest.mock import patch

from idle_intelligence.discovery import candidates, endpoint, fetch
from idle_intelligence.inputs import normalize
from idle_intelligence.scheduler import run
from tests.support import Case
from tracks import MODULES, bounty, insight, opensource, research


class Tracks(Case):
    def test_all_recipes(self):
        for name, module in MODULES.items():
            data = normalize(self.sample(name), self.policy)["data"]
            result = module.work(data)
            self.assertTrue(module.check(data, result)[0], name)
            self.assertGreater(len(result["summary"]), 3)

    def test_balance_at_and_below_threshold(self):
        data = self.sample("bounty")["data"]
        result = bounty.work(data)
        self.assertAlmostEqual(float(result["balance"]), 20)
        self.assertAlmostEqual(float(result["threshold"]), 160 / 450)
        result["balance"] = "9"
        self.assertFalse(bounty.check(data, result)[0])
        result = bounty.work(dict(data, hours=20))
        self.assertIn("不保本", result["body"])
        self.assertLess(float(result["balance"]), 0)

    def test_invalid_probability_and_cost(self):
        for key, value in (
            ("hours", 0),
            ("hourly_value", -1),
            ("fee_rate", 1),
            ("probability", 1.01),
            ("fee_rate", float("nan")),
            ("hours", True),
        ):
            data = self.sample("bounty")["data"]
            data[key] = value
            with self.assertRaises(ValueError):
                bounty.validate(data)

    def test_exact_p_matches_exhaustive_small_samples(self):
        source = self.sample()["data"]
        for n in range(1, 10):
            for k in range(n + 1):
                data = dict(
                    source, baseline=[0] * n, candidate=[1] * k + [-1] * (n - k), higher_is_better=True
                )
                result = research.work(data)
                tails = sum(
                    abs(2 * sum(s) - n) >= abs(2 * k - n) for s in itertools.product([0, 1], repeat=n)
                )
                self.assertEqual(result["p"], tails / 2**n)
                self.assertTrue(research.check(data, result)[0])

    def test_ties_directions_and_bounds(self):
        data = self.sample()["data"]
        result = research.work(data)
        self.assertEqual((result["wins"], result["losses"], result["p"]), (6, 1, 0.125))
        self.assertEqual(research.work(dict(data, higher_is_better=True))["mean"], -result["mean"])
        self.assertIsNone(research.work(dict(data, candidate=data["baseline"]))["p"])
        for values in ([], [1, 2], [math.inf] * 8, [True] * 8, ["3"] * 8):
            with self.assertRaises(ValueError):
                research.validate(dict(data, candidate=values))

    def test_insight_rejects_duplicates_politics_and_missing_facts(self):
        data = self.sample("insight")["data"]
        for change in (
            {"sources": []},
            {"sources": [data["sources"][0]] * 2},
            {"nonpolitical": False},
            {"mechanism": data["common"]},
            {"boundary": " "},
        ):
            with self.assertRaises(ValueError):
                insight.validate(dict(data, **change))

    def test_insight_validation_matches_three_line_limit(self):
        data = dict(
            self.sample("insight")["data"],
            observation="观" * 80,
            mechanism="机" * 80,
            boundary="界" * 80,
        )
        with self.assertRaisesRegex(ValueError, "240"):
            insight.validate(data)
        data["boundary"] = "界" * 78
        insight.validate(data)
        draft = insight.work(data)
        self.assertEqual(len(draft["brief"]), 240)
        self.assertTrue(insight.check(data, draft)[0])
        data["boundary"] = "界" * 79
        with self.assertRaisesRegex(ValueError, "240"):
            insight.validate(data)

    def test_insight_rejects_multiline_claims(self):
        data = self.sample("insight")["data"]
        for field in ("observation", "mechanism", "boundary"):
            for separator in ("\n", "\r\n", "\u2028", "\u2029"):
                broken = dict(data)
                broken[field] = broken[field] + separator + "extra"
                with self.subTest(field=field, separator=separator):
                    with self.assertRaisesRegex(ValueError, "一行"):
                        insight.validate(broken)
        with self.assertRaisesRegex(ValueError, "一行"):
            self.new(dict(self.sample("insight"), data=dict(data, observation="one\ntwo")))

    def test_insight_strips_surrounding_line_separators_from_summary(self):
        data = self.sample("insight")["data"]
        for separator in ("\n", "\r", "\u2028", "\u2029"):
            padded = dict(data, observation=separator + data["observation"] + separator)
            insight.validate(padded)
            result = insight.work(padded)
            self.assertEqual(result["summary"], data["observation"].strip())
            self.assertEqual(len(result["brief"].splitlines()), 3)

    def test_repair_respects_fences_fragment_and_ambiguity(self):
        data = {
            "files": ["a/readme.md", "b/reference.md", "c/x.md", "d/x.md"],
            "documents": {
                "a/readme.md": "[one](reference.md?s=2#go) [two](x.md)\n"
                "~~~\n[example](gone.md)\n~~~\n"
                "![img](reference.md) [outside](https://example.org/guide.md)\n"
            },
        }
        opensource.validate(data)
        result = opensource.work(data)
        self.assertEqual(result["checked"], 2)
        self.assertEqual(result["findings"][0][-1], "../b/reference.md?s=2#go")
        self.assertIsNone(result["findings"][1][-1])
        self.assertTrue(opensource.check(data, result)[0])
        result["patch"] = "unexpected"
        self.assertFalse(opensource.check(data, result)[0])

    def test_link_lookup_respects_case_insensitive_filesystems(self):
        data = {
            "files": ["docs/Guide.md"],
            "documents": {"README.md": "[guide](docs/guide.md)\n"},
        }
        with patch("tracks.opensource.os.path.normcase", side_effect=lambda value: value.casefold()):
            result = opensource.work(data)
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["patch"], "")
        with patch("tracks.opensource.os.path.normcase", side_effect=lambda value: value):
            result = opensource.work(data)
        self.assertEqual(len(result["findings"]), 1)

    def test_link_parser_respects_escapes_and_html_comments(self):
        text = (
            "literal \\[not a link](gone.md)\n"
            "<!-- [not a link](gone.md) -->\n"
            "\\![real link](gone.md)\n"
        )
        data = {"files": ["README.md", "docs/gone.md"], "documents": {"README.md": text}}
        result = opensource.work(data)
        self.assertEqual(result["checked"], 1)
        self.assertEqual(result["findings"], [["README.md", 3, "gone.md", "docs/gone.md"]])
        self.assertTrue(opensource.check(data, result)[0])
        _, _, corrected = opensource.inspect(data, data["documents"])
        self.assertEqual(
            corrected["README.md"],
            text.replace("![real link](gone.md)", "![real link](docs/gone.md)"),
        )

    def test_link_parser_does_not_start_comments_inside_code(self):
        text = "`<!--`\n[real](gone.md)\n    <!--\n[also real](gone.md)\n"
        data = {"files": ["README.md", "docs/gone.md"], "documents": {"README.md": text}}
        result = opensource.work(data)
        self.assertEqual(result["checked"], 2)
        self.assertEqual([item[1] for item in result["findings"]], [2, 4])

    def test_link_parser_handles_fence_and_comment_boundaries(self):
        cases = [
            ("``` <!--\n[inside](gone.md)\n```\n[real](gone.md)\n", [4]),
            ("<!-- comment --> ```\n[real](gone.md)\n```\n", [2]),
            ("\\<!--\n[real](gone.md)\n", [2]),
            ("\\\\<!--\n[inside](gone.md)\n-->\n[real](gone.md)\n", [4]),
        ]
        for text, expected_lines in cases:
            with self.subTest(text=text):
                data = {"files": ["README.md", "docs/gone.md"], "documents": {"README.md": text}}
                result = opensource.work(data)
                self.assertEqual([item[1] for item in result["findings"]], expected_lines)

    def test_opensource_rejects_control_characters_in_documents(self):
        for control in ("\x1b", "\x7f", "\x85"):
            data = {"files": ["README.md"], "documents": {"README.md": f"[bad](gone{control}.md)\n"}}
            with self.subTest(control=control):
                with self.assertRaisesRegex(ValueError, "控制字符"):
                    opensource.validate(data)

    def test_opensource_accepts_empty_documents_and_normal_whitespace(self):
        for content in ("", "\t\r\n"):
            data = {"files": ["README.md"], "documents": {"README.md": content}}
            opensource.validate(data)
            result = opensource.work(data)
            self.assertTrue(opensource.check(data, result)[0])

    def test_bad_paths_and_extra_fields(self):
        for bad in ("../x", "a/../x", "/x", "C:/x", "x\nheader"):
            raw = self.sample("opensource")
            raw["data"]["files"].append(bad)
            with self.assertRaises(ValueError):
                self.new(raw)
        for change in (
            {"command": "test"},
            {"title": "a\nb"},
            {"stage": "delivered"},
            {"track": "unknown"},
            {"tokens": False},
            {"value": 8},
        ):
            with self.assertRaises(ValueError):
                self.new(dict(self.sample(), **change))

    def test_inbox_dedupe_keeps_original_files_and_limits(self):
        inbox = self.home / "inbox"
        (inbox / "insight-one.md").write_text("# 观察\n记录", encoding="utf-8-sig")
        (inbox / "sample.json").write_text(json.dumps(self.sample()), encoding="utf-8")
        (inbox / "invalid.json").write_text('{"track":"a","track":"b"}', encoding="utf-8")
        (inbox / "too-big.md").write_bytes(b"A" * (self.policy.max_bytes + 1))
        (inbox / "script.py").write_text("raise RuntimeError()", encoding="utf-8")
        with patch("idle_intelligence.discovery.fetch", side_effect=AssertionError):
            first = run(self.engine)
        self.assertEqual((len(first["added"]), len(first["errors"])), (2, 2))
        self.assertEqual(run(self.engine)["added"], [])
        self.assertEqual(len(list(inbox.iterdir())), 5)
        self.assertEqual(self.store.tasks()[0]["track"], "insight")
        self.assertFalse(self.engine.add(dict(self.sample(), value=1))[1])

    def test_public_metadata_filtered_and_no_item_fetched(self):
        records = [
            {"title": "Improve memory", "html_url": "https://github.com/r/r/issues/1", "state": "open"}
        ]
        self.assertEqual(len(candidates("opensource", 2, lambda _: {"items": records})), 1)
        malformed = [
            dict(records[0], title="Bad IPv6", html_url="https://[::1"),
            dict(records[0], title="Bad whitespace", html_url="https://github.com/r/r/issues/2\n"),
        ]
        result = candidates("opensource", 3, lambda _: {"items": [*records, *malformed]})
        self.assertEqual([item["title"] for item in result], ["Improve memory"])
        for change in (
            {"state": "closed"},
            {"html_url": "http://localhost:9010"},
            {"assignees": ["a"]},
            {"pull_request": {"id": 1}},
        ):
            changed = [dict(records[0], **change)]
            self.assertEqual(candidates("bounty", 2, lambda _, items=changed: {"items": items}), [])
        stories = [
            {"title": t, "objectID": "1"}
            for t in ("AI government policy", "elections and science", "other news", "Open source software")
        ]
        self.assertEqual(len(candidates("insight", 2, lambda _: {"hits": stories})), 1)
        item = {"title": "work", "doi": "https://doi.org/10.1111/xyz", "is_retracted": True}
        self.assertEqual(candidates("research", 2, lambda _: {"results": [item]}), [])
        self.assertIn("title.search", endpoint("research", 2))
        with self.assertRaises(ValueError):
            candidates("bounty", 2, lambda _: {"other": 1})

    def test_public_source_rejects_deep_json_and_control_characters(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self, _):
                return ("[" * 100000 + "]" * 100000).encode()

        with patch("idle_intelligence.discovery.build_opener") as opener:
            opener.return_value.open.return_value = Response()
            with self.assertRaisesRegex(ValueError, "嵌套过深"):
                fetch("https://example.test")

        valid = {"title": "Improve\tmemory\nnow", "html_url": "https://github.com/r/r/issues/1", "state": "open"}
        records = [
            dict(valid, title="Bad \x1b[31mtitle"),
            dict(valid, title="Bad \x07title"),
            dict(valid, html_url="https://github.com/r/r/issues/1\x1b"),
            dict(valid, html_url="https://github.com/r/r/issues/1\x00"),
            valid,
        ]
        result = candidates("opensource", 5, lambda _: {"items": records})
        self.assertEqual([item["title"] for item in result], ["Improve memory now"])

    def test_public_source_converts_http_protocol_failures(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self, _):
                raise IncompleteRead(b"partial", 10)

        with patch("idle_intelligence.discovery.build_opener") as opener:
            opener.return_value.open.return_value = Response()
            with self.assertRaisesRegex(ValueError, "读取不完整"):
                fetch("https://example.test")
        with patch("idle_intelligence.discovery.build_opener") as opener:
            opener.return_value.open.side_effect = BadStatusLine("bad status")
            with self.assertRaisesRegex(ValueError, "读取不完整"):
                fetch("https://example.test")

    def test_feed_settings_and_title_change(self):
        self.assertIn("robotics", endpoint("research", 1, research_topic="robotics"))
        self.assertIn("language%3Arust", endpoint("opensource", 1, opensource_language="rust"))
        spec = {"title": "initial", "source": "https://github.com/r/r/issues/1", "track": "opensource"}
        uid, created = self.engine.add(spec, "公开发现")
        self.assertTrue(created)
        self.assertEqual(self.engine.add(dict(spec, title="edited"), "公开发现"), (uid, False))

    def test_control_characters_are_rejected(self):
        for field, value in (("title", "bad\x7f"), ("brief", "bad\x85")):
            with self.assertRaisesRegex(ValueError, "控制字符"):
                self.new(dict(self.sample(), **{field: value}))
