import unittest
from math import inf, isinf

from idle_intelligence.policy import ROOT
from tracks.research.detection_eval import (
    aggregate_backgrounds,
    aggregate_targets,
    background_metrics,
    connected_components,
    equal_weight,
    hand_cases,
    match_predictions,
    select_threshold,
    target_metrics,
)


class DetectionEval(unittest.TestCase):
    def test_hand_cases_match_frozen_anchors(self):
        cases = hand_cases()
        case_a = cases["A"]["target"]
        self.assertEqual((case_a["hits"], case_a["misses"], case_a["false_positives"]), (0, 1, 0))
        self.assertEqual(case_a["target_recall"], 0)
        self.assertEqual(case_a["target_fp_per_mpx"], 0)
        self.assertIsNone(cases["A"]["background"])

        case_b = cases["B"]["target"]
        self.assertEqual((case_b["hits"], case_b["misses"], case_b["false_positives"]), (1, 0, 1))
        self.assertEqual(case_b["target_recall"], 1)
        self.assertAlmostEqual(case_b["target_fp_per_mpx"], 3.0517578125)
        self.assertIsNone(cases["B"]["background"])

        case_c = cases["C"]["background"]
        self.assertEqual(case_c["false_positives"], 2)
        self.assertEqual(case_c["frames"], 2)
        self.assertEqual(case_c["alarm_frames"], 1)
        self.assertAlmostEqual(case_c["background_fp_per_mpx"], 3.0517578125)
        self.assertEqual(case_c["background_alarm_rate"], 0.5)
        self.assertIsNone(cases["C"]["target"])

    def test_connected_components_require_explicit_connectivity(self):
        mask = [[1, 0], [0, 1]]
        four = connected_components(mask, 4)
        eight = connected_components(mask, 8)
        self.assertEqual([target["area"] for target in four], [1, 1])
        self.assertEqual(len(eight), 1)
        self.assertEqual(eight[0]["area"], 2)
        self.assertEqual((eight[0]["x"], eight[0]["y"]), (0.5, 0.5))
        with self.assertRaises(ValueError):
            connected_components(mask, 5)
        with self.assertRaises(ValueError):
            connected_components([[1], [1, 0]], 4)

    def test_matching_is_greedy_deterministic_and_does_not_deduplicate(self):
        targets = [
            {"label": 1, "x": 0, "y": 0, "area": 1},
            {"label": 2, "x": 2, "y": 0, "area": 1},
        ]
        predictions = [
            {"x": 1, "y": 0, "score": 0.5},
            {"x": 1, "y": 0, "score": 0.5},
        ]
        result = match_predictions(targets, predictions, 2)
        self.assertEqual((result["hits"], result["misses"], result["false_positives"]), (2, 0, 0))
        self.assertEqual([match["target"] for match in result["matches"]], [1, 2])

        one_target = targets[:1]
        tied_scores = [
            {"x": 0, "y": 1, "score": 1},
            {"x": 0, "y": 0, "score": 1},
        ]
        result = match_predictions(one_target, tied_scores, 2)
        self.assertEqual(result["matches"][0]["prediction"], 1)
        self.assertEqual(result["false_positive_indices"], [0])

        nearest = [
            {"label": 1, "x": 0, "y": 0, "area": 1},
            {"label": 2, "x": 3, "y": 0, "area": 1},
        ]
        result = match_predictions(nearest, [{"x": 2, "y": 0, "score": 1}], 2)
        self.assertEqual(result["matches"][0]["target"], 2)

    def test_rational_centroid_exact_tie_uses_target_label(self):
        mask = [[1, 1, 0, 1, 1, 0], [1, 0, 0, 0, 1, 0], [0, 0, 0, 0, 0, 0]]
        targets = connected_components(mask, 4)
        self.assertEqual(
            [
                (
                    target["x_numerator"],
                    target["x_denominator"],
                    target["y_numerator"],
                    target["y_denominator"],
                )
                for target in targets
            ],
            [(1, 3, 1, 3), (11, 3, 1, 3)],
        )
        predictions = [{"x": 2, "y": 0, "score": 1}, {"x": 0, "y": 0, "score": 0.5}]
        result = match_predictions(targets, predictions, 2)
        self.assertEqual((result["hits"], result["misses"], result["false_positives"]), (1, 1, 1))
        self.assertEqual([match["target"] for match in result["matches"]], [1])
        self.assertEqual(result["matches"][0]["prediction"], 0)
        self.assertAlmostEqual(result["matches"][0]["distance"], (26 / 9) ** 0.5)
        self.assertEqual(result["missed_targets"], [2])
        self.assertEqual(result["false_positive_indices"], [1])

    def test_matching_does_not_treat_near_tie_as_exact_tie(self):
        targets = connected_components(
            [[1, 1, 0, 1, 1, 0], [1, 0, 0, 0, 1, 0], [0, 0, 0, 0, 0, 0]], 4
        )
        result = match_predictions(targets, [{"x": 2.0000000000000004, "y": 0, "score": 1}], 2)
        self.assertEqual(result["matches"][0]["target"], 2)
        self.assertEqual((result["hits"], result["misses"], result["false_positives"]), (1, 1, 0))

    def test_zero_denominators_are_not_applicable(self):
        target = target_metrics([], [], 640, 512)
        self.assertIsNone(target["target_recall"])
        self.assertEqual(target["target_fp_per_mpx"], 0)
        background = background_metrics([], 640, 512)
        self.assertIsNone(background["background_fp_per_mpx"])
        self.assertIsNone(background["background_alarm_rate"])
        self.assertIsNone(aggregate_targets([])["target_recall"])
        self.assertIsNone(aggregate_backgrounds([])["background_alarm_rate"])

    def test_threshold_selection_is_inclusive_and_includes_all_reject(self):
        images = [
            {
                "targets": [{"label": 1, "x": 0, "y": 0, "area": 1}],
                "predictions": [
                    {"x": 0, "y": 0, "score": 0.9},
                    {"x": 10, "y": 10, "score": 0.8},
                ],
                "pixels": 1_000_000,
            }
        ]
        result = select_threshold(images, max_fp_per_mpx=0.5)
        selected = result["selected"]
        self.assertEqual(selected["threshold"], 0.9)
        self.assertEqual(selected["hits"], 1)
        self.assertEqual(selected["false_positives"], 0)
        self.assertTrue(any(candidate["all_reject"] for candidate in result["candidates"]))

        rejected = select_threshold(
            [{"targets": images[0]["targets"], "predictions": [], "pixels": 1_000_000}]
        )
        self.assertTrue(isinf(rejected["selected"]["threshold"]))
        self.assertTrue(rejected["selected"]["all_reject"])

    def test_aggregation_and_equal_weight_use_explicit_denominators(self):
        target_rows = [
            target_metrics([{"label": 1, "x": 0, "y": 0, "area": 1}], [], 640, 512),
            target_metrics(
                [{"label": 1, "x": 0, "y": 0, "area": 1}],
                [{"x": 0, "y": 0, "score": 1}],
                640,
                512,
            ),
        ]
        targets = aggregate_targets(target_rows)
        self.assertEqual((targets["hits"], targets["misses"]), (1, 1))
        self.assertEqual(targets["target_recall"], 0.5)

        backgrounds = aggregate_backgrounds(
            [
                background_metrics([[{"x": 0, "y": 0, "score": 1}]], 640, 512),
                background_metrics([[]], 640, 512),
            ]
        )
        self.assertEqual(backgrounds["alarm_frames"], 1)
        self.assertEqual(backgrounds["frames"], 2)
        self.assertEqual(backgrounds["background_alarm_rate"], 0.5)

        weighted = equal_weight(
            [
                {"target_recall": 1, "target_fp_per_mpx": 2, "background_fp_per_mpx": None},
                {"target_recall": 0, "target_fp_per_mpx": 4, "background_fp_per_mpx": 6},
            ]
        )
        self.assertEqual(weighted["target_recall"], 0.5)
        self.assertEqual(weighted["target_fp_per_mpx"], 3)
        self.assertEqual(weighted["background_fp_per_mpx"], 6)

    def test_invalid_inputs_fail_closed(self):
        with self.assertRaises(ValueError):
            match_predictions([], [], 0)
        with self.assertRaises(ValueError):
            match_predictions(
                [
                    {"label": 1, "x": 0, "y": 0, "area": 1},
                    {"label": 1, "x": 1, "y": 1, "area": 1},
                ],
                [],
            )
        with self.assertRaises(ValueError):
            match_predictions([], [{"x": 0, "y": 0, "score": inf}])
        with self.assertRaises(ValueError):
            select_threshold([], 5)

    def test_protocol_document_keeps_freeze_and_stop_conditions(self):
        text = (ROOT / "tracks/research/local_mean_vs_tophat_protocol.md").read_text(encoding="utf-8")
        for phrase in ("全拒绝", "待核对项", "探索性结果", "A 为 0 命中、1 漏检、0 误报"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
