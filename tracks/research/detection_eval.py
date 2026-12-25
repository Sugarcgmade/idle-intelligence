"""Method-agnostic scoring for the frozen detection comparison protocol."""

from collections import deque
from fractions import Fraction
from math import inf

from ..fields import integer, keys, number, require

PIXELS_640x512 = 640 * 512


def _decimal_fraction(value, name, low=-10**12, high=10**12):
    """Interpret a finite JSON number by its shortest decimal representation."""
    number(value, name, low, high)
    return Fraction(str(value))


def per_million(points, pixels):
    integer(points, "点数", 0, 10**15)
    integer(pixels, "像素数", 0, 10**15)
    return points * 1_000_000 / pixels if pixels else None


def connected_components(mask, connectivity):
    """Label a rectangular binary mask and return native-pixel centroids."""
    integer(connectivity, "连通性", 4, 8)
    require(connectivity in (4, 8), "连通性只能为 4 或 8")
    require(isinstance(mask, (list, tuple)) and mask, "掩码不能为空")
    width = len(mask[0]) if isinstance(mask[0], (list, tuple)) else 0
    require(width > 0, "掩码宽度必须为正")
    for row in mask:
        require(isinstance(row, (list, tuple)) and len(row) == width, "掩码必须是矩形")
        require(all(type(value) in (bool, int) and value in (0, 1) for value in row), "掩码只能含 0 或 1")

    height = len(mask)
    seen = set()
    targets = []
    for y in range(height):
        for x in range(width):
            if not mask[y][x] or (x, y) in seen:
                continue
            label = len(targets) + 1
            queue = deque([(x, y)])
            seen.add((x, y))
            area = 0
            sum_x = 0
            sum_y = 0
            while queue:
                cx, cy = queue.popleft()
                area += 1
                sum_x += cx
                sum_y += cy
                neighbors = ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1))
                if connectivity == 8:
                    neighbors += (
                        (cx - 1, cy - 1),
                        (cx + 1, cy - 1),
                        (cx - 1, cy + 1),
                        (cx + 1, cy + 1),
                    )
                for nx, ny in neighbors:
                    if 0 <= nx < width and 0 <= ny < height and mask[ny][nx] and (nx, ny) not in seen:
                        seen.add((nx, ny))
                        queue.append((nx, ny))
            targets.append(
                {
                    "label": label,
                    "x": sum_x / area,
                    "y": sum_y / area,
                    "area": area,
                    "x_numerator": sum_x,
                    "x_denominator": area,
                    "y_numerator": sum_y,
                    "y_denominator": area,
                }
            )
    return targets


def normalize_predictions(predictions):
    require(isinstance(predictions, (list, tuple)), "预测必须是列表")
    normalized = []
    for index, item in enumerate(predictions):
        keys(item, ("x", "y", "score"))
        normalized.append(
            {
                "index": index,
                "x": number(item["x"], "预测 x", -10**12, 10**12),
                "y": number(item["y"], "预测 y", -10**12, 10**12),
                "score": number(item["score"], "预测分数", -10**12, 10**12),
                "order": index,
            }
        )
    return sorted(
        normalized,
        key=lambda item: (-item["score"], item["y"], item["x"], item["order"], item["index"]),
    )


def normalize_targets(targets):
    require(isinstance(targets, (list, tuple)), "目标必须是列表")
    normalized = []
    labels = set()
    exact_fields = ("x_numerator", "x_denominator", "y_numerator", "y_denominator")
    for item in targets:
        optional = exact_fields if isinstance(item, dict) and all(key in item for key in exact_fields) else ()
        keys(item, ("label", "x", "y", "area"), optional)
        label = integer(item["label"], "目标编号", 1, 10**12)
        require(label not in labels, "目标编号重复")
        labels.add(label)
        x_decimal = _decimal_fraction(item["x"], "目标 x")
        y_decimal = _decimal_fraction(item["y"], "目标 y")
        if all(key in item for key in exact_fields):
            x_numerator = integer(item["x_numerator"], "目标 x 分子", -10**400, 10**400)
            x_denominator = integer(item["x_denominator"], "目标 x 分母", 1, 10**400)
            y_numerator = integer(item["y_numerator"], "目标 y 分子", -10**400, 10**400)
            y_denominator = integer(item["y_denominator"], "目标 y 分母", 1, 10**400)
            x_exact = Fraction(x_numerator, x_denominator)
            y_exact = Fraction(y_numerator, y_denominator)
            require(
                -10**12 <= x_exact <= 10**12 and -10**12 <= y_exact <= 10**12,
                "目标精确质心超出范围",
            )
            require(
                item["x"] == float(x_exact) and item["y"] == float(y_exact),
                "目标精确质心与 x/y 显示值不一致",
            )
        else:
            x_exact, y_exact = x_decimal, y_decimal
            x_numerator, x_denominator = x_exact.as_integer_ratio()
            y_numerator, y_denominator = y_exact.as_integer_ratio()
        normalized.append(
            {
                "label": label,
                "x": item["x"],
                "y": item["y"],
                "area": integer(item["area"], "目标面积", 1, 10**15),
                "x_numerator": x_numerator,
                "x_denominator": x_denominator,
                "y_numerator": y_numerator,
                "y_denominator": y_denominator,
            }
        )
    return sorted(normalized, key=lambda item: item["label"])


def match_predictions(targets, predictions, radius=3):
    """Greedily match score-ordered predictions to unmatched target centroids."""
    radius_exact = _decimal_fraction(radius, "匹配半径", 0, 10**12)
    radius_squared = radius_exact * radius_exact
    require(radius > 0, "匹配半径必须为正")
    target_rows = normalize_targets(targets)
    prediction_rows = normalize_predictions(predictions)
    unmatched = {target["label"]: target for target in target_rows}
    matches = []
    false_positives = []
    for prediction in prediction_rows:
        prediction_x = _decimal_fraction(prediction["x"], "预测 x")
        prediction_y = _decimal_fraction(prediction["y"], "预测 y")
        candidates = []
        for label, target in unmatched.items():
            target_x = Fraction(target["x_numerator"], target["x_denominator"])
            target_y = Fraction(target["y_numerator"], target["y_denominator"])
            distance_squared = (prediction_x - target_x) ** 2 + (prediction_y - target_y) ** 2
            if distance_squared <= radius_squared:
                candidates.append((distance_squared, label))
        if not candidates:
            false_positives.append(prediction["index"])
            continue
        distance_squared, label = min(candidates)
        matches.append(
            {
                "prediction": prediction["index"],
                "target": label,
                "distance": float(distance_squared) ** 0.5,
                "score": prediction["score"],
            }
        )
        del unmatched[label]
    return {
        "hits": len(matches),
        "misses": len(unmatched),
        "false_positives": len(false_positives),
        "matches": matches,
        "missed_targets": sorted(unmatched),
        "false_positive_indices": false_positives,
    }


def target_metrics(targets, predictions, width, height, radius=3):
    integer(width, "图像宽度", 1, 10**12)
    integer(height, "图像高度", 1, 10**12)
    result = match_predictions(targets, predictions, radius)
    pixels = width * height
    target_count = len(targets)
    return {
        **result,
        "targets": target_count,
        "pixels": pixels,
        "target_recall": result["hits"] / target_count if target_count else None,
        "target_fp_per_mpx": per_million(result["false_positives"], pixels),
    }


def background_metrics(predictions_per_image, width, height):
    integer(width, "图像宽度", 1, 10**12)
    integer(height, "图像高度", 1, 10**12)
    require(isinstance(predictions_per_image, (list, tuple)), "背景预测必须是列表")
    counts = [len(normalize_predictions(items)) for items in predictions_per_image]
    frames = len(counts)
    pixels = frames * width * height
    false_positives = sum(counts)
    alarm_frames = sum(count > 0 for count in counts)
    return {
        "false_positives": false_positives,
        "alarm_frames": alarm_frames,
        "frames": frames,
        "pixels": pixels,
        "background_fp_per_mpx": per_million(false_positives, pixels),
        "background_alarm_rate": alarm_frames / frames if frames else None,
    }


def aggregate_targets(rows):
    require(isinstance(rows, (list, tuple)), "目标图结果必须是列表")
    totals = {
        key: sum(row[key] for row in rows)
        for key in ("hits", "misses", "false_positives", "targets", "pixels")
    }
    return {
        **totals,
        "target_recall": totals["hits"] / totals["targets"] if totals["targets"] else None,
        "target_fp_per_mpx": per_million(totals["false_positives"], totals["pixels"]),
    }


def aggregate_backgrounds(rows):
    require(isinstance(rows, (list, tuple)), "背景图结果必须是列表")
    totals = {
        key: sum(row[key] for row in rows)
        for key in ("false_positives", "alarm_frames", "frames", "pixels")
    }
    return {
        **totals,
        "background_fp_per_mpx": per_million(totals["false_positives"], totals["pixels"]),
        "background_alarm_rate": totals["alarm_frames"] / totals["frames"] if totals["frames"] else None,
    }


def equal_weight(groups):
    """Macro-average reported metrics; overlapping groups remain sensitivity-only."""
    require(isinstance(groups, (list, tuple)) and groups, "分组结果不能为空")
    names = ("target_recall", "target_fp_per_mpx", "background_fp_per_mpx", "background_alarm_rate")
    result = {}
    for name in names:
        values = [group[name] for group in groups if group.get(name) is not None]
        result[name] = sum(values) / len(values) if values else None
    return result


def select_threshold(images, max_fp_per_mpx=5, radius=3):
    """Select a development threshold, including the all-reject working point."""
    require(isinstance(images, (list, tuple)) and images, "开发集图像不能为空")
    number(max_fp_per_mpx, "开发误报预算", 0, 10**12)
    normalized = []
    scores = set()
    for image in images:
        keys(image, ("targets", "predictions", "pixels"))
        pixels = integer(image["pixels"], "原生像素数", 1, 10**15)
        predictions = image["predictions"]
        scores.update(prediction["score"] for prediction in normalize_predictions(predictions))
        normalized.append((image["targets"], predictions, pixels))
    candidates = []
    for threshold in [*sorted(scores, reverse=True), inf]:
        hits = misses = false_positives = targets = pixels = 0
        for target_rows, predictions, image_pixels in normalized:
            kept = [item for item in predictions if item["score"] >= threshold]
            result = match_predictions(target_rows, kept, radius)
            hits += result["hits"]
            misses += result["misses"]
            false_positives += result["false_positives"]
            targets += len(target_rows)
            pixels += image_pixels
        density = per_million(false_positives, pixels)
        candidates.append(
            {
                "threshold": threshold,
                "all_reject": threshold == inf,
                "hits": hits,
                "misses": misses,
                "false_positives": false_positives,
                "targets": targets,
                "pixels": pixels,
                "target_recall": hits / targets if targets else None,
                "target_fp_per_mpx": density,
                "feasible": density <= max_fp_per_mpx,
            }
        )
    feasible = [candidate for candidate in candidates if candidate["feasible"]]
    selected = min(
        feasible,
        key=lambda candidate: (
            -(candidate["target_recall"] or 0),
            candidate["target_fp_per_mpx"],
            -candidate["threshold"],
        ),
    )
    return {"selected": selected, "candidates": candidates}


def hand_cases():
    """Return the three frozen scorer inputs and their independently known answers."""
    target = [{"label": 1, "x": 100, "y": 100, "area": 1}]
    case_b_predictions = [
        {"x": 100, "y": 100, "score": 0.9},
        {"x": 101, "y": 100, "score": 0.1},
    ]
    return {
        "A": {
            "target": target_metrics(target, [], 640, 512),
            "background": None,
        },
        "B": {
            "target": target_metrics(target, case_b_predictions, 640, 512),
            "background": None,
        },
        "C": {
            "target": None,
            "background": background_metrics(
                [
                    [{"x": 10, "y": 10, "score": 0.8}, {"x": 20, "y": 20, "score": 0.7}],
                    [],
                ],
                640,
                512,
            ),
        },
    }
