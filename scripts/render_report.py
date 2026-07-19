#!/usr/bin/env python3
"""Safely render the fixed report template from structured JSON data."""

from __future__ import annotations

import argparse
import html
import json
import math
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TEMPLATE = ROOT / "assets" / "评估报告HTML模板.html"
VALIDATOR = ROOT / "scripts" / "validate_report.py"
PLACEHOLDER_RE = re.compile(r"\{\{([^{}]+)\}\}")

FRAGMENT_KEYS = {
    "能力项明细行",
    "差距分析行",
    "场景问题与反馈卡",
    "预评实评对比行",
    "HR干预留痕内容",
    "发展建议行",
    "重点关注项",
}

CLASS_ALLOWLISTS = {
    "综合结论色": {"pass", "warn", "fail"},
    "门槛1判定色": {"pass", "warn", "fail"},
    "门槛2判定色": {"pass", "warn", "fail"},
    "门槛3判定色": {"pass", "warn", "fail"},
    "场景验证显示类": {"", "is-hidden"},
    "对比图显示类": {"", "is-hidden"},
}

SCORE_FIELDS = {
    "硬性得分", "专业得分", "经验得分", "绩效得分", "匹配度总分",
    "场景验证总分", "门槛1阈值", "门槛3阈值",
}
WEIGHT_FIELDS = {"W1", "W2", "W3", "W4"}
COUNT_FIELDS = {"达标数", "待验数", "部分数", "未体现数"}
NUMBER_FIELDS = SCORE_FIELDS | WEIGHT_FIELDS | {
    "硬性加权", "专业加权", "经验加权", "绩效加权",
    "达标数", "待验数", "部分数", "未体现数", "九宫格编号",
}


class RenderError(ValueError):
    pass


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def finite_number(value: Any, label: str, minimum: float = 0, maximum: float = 100) -> float:
    if isinstance(value, bool):
        raise RenderError(f"{label} 必须是数字")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise RenderError(f"{label} 必须是数字") from exc
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise RenderError(f"{label} 必须在 {minimum}..{maximum} 范围内")
    return number


def num_text(value: Any, label: str, *, allow_na: bool = True) -> str:
    if value is None or (isinstance(value, str) and value.strip().upper() == "N/A"):
        if allow_na:
            return "N/A"
        raise RenderError(f"{label} 不能为 N/A")
    number = finite_number(value, label)
    return f"{number:.2f}".rstrip("0").rstrip(".")


def scalar_default(key: str) -> str:
    if key in CLASS_ALLOWLISTS:
        return "is-hidden" if key.endswith("显示类") else "warn"
    if key in NUMBER_FIELDS:
        return "N/A"
    if key == "生成时间":
        return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")
    if key == "评估日期":
        return datetime.now().astimezone().strftime("%Y-%m-%d")
    return "材料未提供"


def render_scalars(template: str, fields: Mapping[str, Any]) -> tuple[str, List[str]]:
    keys = sorted(set(PLACEHOLDER_RE.findall(template)) - FRAGMENT_KEYS)
    missing: List[str] = []
    values: Dict[str, str] = {}
    for key in keys:
        raw = fields.get(key)
        if raw is None:
            raw = scalar_default(key)
            if key not in {"生成时间", "评估日期"}:
                missing.append(key)
        if key in CLASS_ALLOWLISTS:
            if not isinstance(raw, str):
                raise RenderError(f"{key} 必须是字符串")
            value = str(raw)
            if value not in CLASS_ALLOWLISTS[key]:
                allowed = ", ".join(repr(item) for item in sorted(CLASS_ALLOWLISTS[key]))
                raise RenderError(f"{key} 只允许 {allowed}")
            values[key] = value
        elif key in WEIGHT_FIELDS:
            values[key] = num_text(raw, key, allow_na=False)
        elif key in NUMBER_FIELDS and str(raw).strip().upper() != "N/A":
            numeric_text = num_text(raw, key)
            numeric_value = float(numeric_text)
            if key in COUNT_FIELDS and not numeric_value.is_integer():
                raise RenderError(f"{key} 必须是非负整数")
            if key == "九宫格编号" and (not numeric_value.is_integer() or not 1 <= numeric_value <= 9):
                raise RenderError("九宫格编号必须是 1..9 的整数或 N/A")
            values[key] = numeric_text
        else:
            if not isinstance(raw, str) or not raw.strip():
                raise RenderError(f"{key} 必须是非空字符串")
            values[key] = esc(raw)

    numeric_weights = [fields.get(key) for key in sorted(WEIGHT_FIELDS)]
    if all(value is not None and str(value).strip().upper() != "N/A" for value in numeric_weights):
        total = sum(finite_number(value, key) for key, value in zip(sorted(WEIGHT_FIELDS), numeric_weights))
        if abs(total - 100) > 0.01:
            raise RenderError(f"四维权重合计必须为 100，当前为 {total:g}")

    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    return template, missing


def optional_number(value: Any, label: str) -> Optional[float]:
    if value is None or (isinstance(value, str) and value.strip().upper() == "N/A"):
        return None
    return finite_number(value, label)


def validate_calculations(data: Mapping[str, Any], fields: Mapping[str, Any]) -> None:
    dimensions = [
        ("W1", "硬性得分", "硬性加权"),
        ("W2", "专业得分", "专业加权"),
        ("W3", "经验得分", "经验加权"),
        ("W4", "绩效得分", "绩效加权"),
    ]
    weighted_sum = 0.0
    has_dimension_value = False
    for weight_key, score_key, weighted_key in dimensions:
        weight = optional_number(fields.get(weight_key), weight_key)
        score = optional_number(fields.get(score_key), score_key)
        weighted = optional_number(fields.get(weighted_key), weighted_key)
        if score is None:
            if weighted is not None:
                raise RenderError(f"{score_key} 为 N/A 时，{weighted_key} 也必须为 N/A")
            continue
        if weight is None or weighted is None:
            raise RenderError(f"{score_key} 有数值时，{weight_key} 与 {weighted_key} 必须有数值")
        expected = score * weight / 100
        if abs(expected - weighted) > 0.02:
            raise RenderError(f"{weighted_key} 应为 {expected:.2f}，当前为 {weighted:.2f}")
        weighted_sum += weighted
        has_dimension_value = True
    total = optional_number(fields.get("匹配度总分"), "匹配度总分")
    if has_dimension_value:
        if total is None:
            raise RenderError("存在维度分时，匹配度总分不能为 N/A")
        if abs(weighted_sum - total) > 0.02:
            raise RenderError(f"匹配度总分应为 {weighted_sum:.2f}，当前为 {total:.2f}")

    questions = ensure_list(data, "scenario_questions")
    if questions:
        weights = [finite_number(item.get("weight"), f"scenario_questions[{i}].weight") for i, item in enumerate(questions, 1)]
        if abs(sum(weights) - 100) > 0.01:
            raise RenderError(f"场景问题权重合计必须为 100，当前为 {sum(weights):g}")
        final_scores = [optional_number(item.get("final_score"), f"scenario_questions[{i}].final_score") for i, item in enumerate(questions, 1)]
        scenario_total = optional_number(fields.get("场景验证总分"), "场景验证总分")
        if any(score is not None for score in final_scores):
            if any(score is None for score in final_scores):
                raise RenderError("场景最终评分必须全部有值或全部为 N/A")
            expected_total = sum(score * weight / 100 for score, weight in zip(final_scores, weights) if score is not None)
            if scenario_total is None or abs(expected_total - scenario_total) > 0.02:
                actual = "N/A" if scenario_total is None else f"{scenario_total:.2f}"
                raise RenderError(f"场景验证总分应为 {expected_total:.2f}，当前为 {actual}")
        elif scenario_total is not None:
            raise RenderError("场景最终评分均为 N/A 时，场景验证总分也必须为 N/A")


def ensure_list(data: Mapping[str, Any], key: str) -> List[Mapping[str, Any]]:
    if key not in data:
        raise RenderError(f"缺少顶层数组 {key}")
    value = data[key]
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise RenderError(f"{key} 必须是对象数组")
    return value


def ensure_text_list(data: Mapping[str, Any], key: str) -> List[str]:
    if key not in data:
        raise RenderError(f"缺少顶层数组 {key}")
    value = data[key]
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise RenderError(f"{key} 必须是非空字符串数组")
    return value


def require_value(item: Mapping[str, Any], key: str, label: str) -> Any:
    if key not in item or item[key] is None:
        raise RenderError(f"{label}.{key} 必填")
    return item[key]


def required_text(item: Mapping[str, Any], key: str, label: str) -> str:
    value = require_value(item, key, label)
    if not isinstance(value, str) or not value.strip():
        raise RenderError(f"{label}.{key} 必须是非空字符串")
    return value


def render_ability(items: Iterable[Mapping[str, Any]]) -> str:
    status_map = {
        "met": ("具备达标", "pass"),
        "verify": ("具备待验证", "warn"),
        "partial": ("部分具备", "warn"),
        "missing": ("当前材料未见证据", "fail"),
    }
    rows = []
    for index, item in enumerate(items, 1):
        label_key = f"ability_items[{index}]"
        status = required_text(item, "status", label_key)
        if status not in status_map:
            raise RenderError(f"ability_items[{index}].status 必须是 {', '.join(status_map)}")
        score = num_text(require_value(item, "score", label_key), f"ability_items[{index}].score", allow_na=False)
        if status == "missing" and float(score) != 0:
            raise RenderError(f"ability_items[{index}] 标记 missing 时 score 必须为 0")
        label, css = status_map[status]
        rows.append(
            f'<tr data-status="{status}"><td>{esc(required_text(item, "name", label_key))}</td>'
            f'<td>{esc(required_text(item, "required", label_key))}</td>'
            f'<td>{esc(required_text(item, "evidence", label_key))}</td>'
            f'<td class="{css}">{label}</td><td class="num">{score}</td></tr>'
        )
    return "\n".join(rows) or '<tr><td colspan="5">当前材料未提供可渲染的专业能力明细。</td></tr>'


def render_gaps(items: Iterable[Mapping[str, Any]]) -> str:
    level_map = {
        "critical": ("明显差距", "gap-critical"),
        "moderate": ("部分差距", "gap-moderate"),
        "minor": ("待核验差距", "gap-minor"),
    }
    rows = []
    for index, item in enumerate(items, 1):
        label_key = f"gap_items[{index}]"
        level = required_text(item, "level", label_key)
        if level not in level_map:
            raise RenderError(f"gap_items[{index}].level 必须是 {', '.join(level_map)}")
        attrs = ""
        if (item.get("required_score") is None) != (item.get("current_score") is None):
            raise RenderError(f"gap_items[{index}] required_score 与 current_score 必须同时提供或同时省略")
        if item.get("required_score") is not None and item.get("current_score") is not None:
            required_score = num_text(item["required_score"], f"gap_items[{index}].required_score", allow_na=False)
            current_score = num_text(item["current_score"], f"gap_items[{index}].current_score", allow_na=False)
            attrs = f' data-required="{required_score}" data-current="{current_score}"'
        label, css = level_map[level]
        rows.append(
            f'<tr{attrs}><td>{index}</td><td>{esc(required_text(item, "name", label_key))}</td>'
            f'<td>{esc(required_text(item, "required", label_key))}</td>'
            f'<td>{esc(required_text(item, "current", label_key))}</td>'
            f'<td><span class="gap-tag {css}">{label}</span></td>'
            f'<td>{esc(required_text(item, "impact", label_key))}</td></tr>'
        )
    return "\n".join(rows) or '<tr><td colspan="6">当前材料未提供可渲染的差距明细。</td></tr>'


def render_scenario_questions(items: Iterable[Mapping[str, Any]]) -> str:
    rows = []
    for index, item in enumerate(items, 1):
        label_key = f"scenario_questions[{index}]"
        weight = num_text(require_value(item, "weight", label_key), f"scenario_questions[{index}].weight", allow_na=False)
        model_score = num_text(require_value(item, "model_score", label_key), f"scenario_questions[{index}].model_score")
        hr_score = num_text(require_value(item, "hr_score", label_key), f"scenario_questions[{index}].hr_score")
        final_score = num_text(require_value(item, "final_score", label_key), f"scenario_questions[{index}].final_score")
        rows.append(
            f'<tr><td><b>问题{index}</b><br>{esc(required_text(item, "question", label_key))}</td>'
            f'<td>{esc(required_text(item, "abilities", label_key))}</td>'
            f'<td>{esc(required_text(item, "feedback", label_key))}</td>'
            f'<td class="num">{weight}%</td><td class="num">{model_score}</td>'
            f'<td class="num">{hr_score}</td><td class="num">{final_score}</td></tr>'
        )
    if not rows:
        return '<p class="template-empty-block">阶段2–4未进行，暂无场景问题与反馈数据。</p>'
    return (
        '<table class="data-table" aria-label="场景问题与反馈评分"><thead><tr>'
        '<th>问题</th><th>考察能力项</th><th>反馈记录</th><th>权重</th>'
        '<th>模型初评</th><th>HR修改后</th><th>最终评分</th></tr></thead><tbody>'
        + "\n".join(rows) + "</tbody></table>"
    )


def render_scenario_deltas(items: Iterable[Mapping[str, Any]]) -> str:
    rows = []
    for index, item in enumerate(items, 1):
        label_key = f"scenario_deltas[{index}]"
        actual = num_text(require_value(item, "actual", label_key), f"scenario_deltas[{index}].actual", allow_na=False)
        minimum = item.get("estimate_min")
        maximum = item.get("estimate_max")
        attrs = ""
        estimate_text = "N/A（未提供预估区间）"
        if minimum is not None and maximum is not None:
            min_text = num_text(minimum, f"scenario_deltas[{index}].estimate_min", allow_na=False)
            max_text = num_text(maximum, f"scenario_deltas[{index}].estimate_max", allow_na=False)
            if float(min_text) > float(max_text):
                raise RenderError(f"scenario_deltas[{index}] 预估下限不能高于上限")
            attrs = f' data-estimate-min="{min_text}" data-estimate-max="{max_text}" data-actual="{actual}"'
            estimate_text = f"{min_text}-{max_text}"
        rows.append(
            f'<tr{attrs}><td>{esc(required_text(item, "question", label_key))}</td>'
            f'<td>{estimate_text}</td><td class="num">{actual}</td>'
            f'<td>{esc(required_text(item, "note", label_key))}</td></tr>'
        )
    return "\n".join(rows) or '<tr><td colspan="4">阶段4未进行，暂无预评与实评对比数据。</td></tr>'


def render_hr(items: Iterable[Mapping[str, Any]]) -> str:
    rows = []
    for index, item in enumerate(items, 1):
        label_key = f"hr_interventions[{index}]"
        before = num_text(require_value(item, "before", label_key), f"hr_interventions[{index}].before", allow_na=False)
        after = num_text(require_value(item, "after", label_key), f"hr_interventions[{index}].after", allow_na=False)
        rows.append(
            f'<tr><td>{index}</td><td>{esc(required_text(item, "stage", label_key))}</td>'
            f'<td>{esc(required_text(item, "target", label_key))}</td><td class="num">{before}</td>'
            f'<td class="num">{after}</td><td>{esc(required_text(item, "reason", label_key))}</td>'
            f'<td>{esc(required_text(item, "editor", label_key))}</td><td>{esc(required_text(item, "time", label_key))}</td></tr>'
        )
    if not rows:
        return '<p class="template-empty-block">未发生人工调整 / 阶段未进行。</p>'
    return (
        '<table class="data-table" aria-label="HR 人工修改完整留痕"><thead><tr>'
        '<th>序号</th><th>阶段</th><th>修改对象</th><th>修改前</th><th>修改后</th>'
        '<th>理由</th><th>修改人</th><th>时间</th></tr></thead><tbody>'
        + "\n".join(rows) + "</tbody></table>"
    )


def render_development(items: Iterable[Mapping[str, Any]]) -> str:
    rows = []
    for index, item in enumerate(items, 1):
        label_key = f"development_actions[{index}]"
        rows.append(
            f'<tr><td>{index}</td><td>{esc(required_text(item, "gap", label_key))}</td>'
            f'<td>{esc(required_text(item, "action", label_key))}</td>'
            f'<td>{esc(required_text(item, "type", label_key))}</td>'
            f'<td>{esc(required_text(item, "period", label_key))}</td></tr>'
        )
    return "\n".join(rows) or '<tr><td colspan="5">当前材料未提供可渲染的发展建议。</td></tr>'


def render_focus_items(items: Iterable[str]) -> str:
    rows = [f"<li>{esc(item)}</li>" for item in items]
    return "\n".join(rows) or "<li>当前材料未提供可确认的重点关注项。</li>"


def render_fragments(template: str, data: Mapping[str, Any]) -> str:
    fragments = {
        "能力项明细行": render_ability(ensure_list(data, "ability_items")),
        "差距分析行": render_gaps(ensure_list(data, "gap_items")),
        "场景问题与反馈卡": render_scenario_questions(ensure_list(data, "scenario_questions")),
        "预评实评对比行": render_scenario_deltas(ensure_list(data, "scenario_deltas")),
        "HR干预留痕内容": render_hr(ensure_list(data, "hr_interventions")),
        "发展建议行": render_development(ensure_list(data, "development_actions")),
        "重点关注项": render_focus_items(ensure_text_list(data, "focus_items")),
    }
    for key, value in fragments.items():
        template = template.replace("{{" + key + "}}", value)
    return template


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="从结构化 JSON 安全渲染人岗匹配 HTML 报告")
    parser.add_argument("input", type=Path, help="JSON 输入文件")
    parser.add_argument("output", type=Path, help="HTML 输出文件")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise RenderError("JSON 顶层必须是对象")
        if "fields" not in data:
            raise RenderError("缺少顶层对象 fields")
        fields = data["fields"]
        if not isinstance(fields, dict):
            raise RenderError("fields 必须是对象")
        validate_calculations(data, fields)
        template = DEFAULT_TEMPLATE.read_text(encoding="utf-8")
        rendered, missing = render_scalars(template, fields)
        if missing:
            raise RenderError("缺少必填 fields：" + "、".join(missing))
        rendered = render_fragments(rendered, data)
        leftovers = PLACEHOLDER_RE.findall(rendered)
        if leftovers:
            raise RenderError("仍有未处理占位符：" + "、".join(sorted(set(leftovers))))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                suffix=".html",
                prefix=f".{args.output.name}.",
                dir=args.output.parent,
                delete=False,
            ) as temp_file:
                temp_file.write(rendered)
                temp_path = Path(temp_file.name)
            result = subprocess.run([sys.executable, str(VALIDATOR), str(temp_path)], check=False)
            if result.returncode != 0:
                return result.returncode
            temp_path.replace(args.output)
            temp_path = None
            return 0
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
    except (OSError, json.JSONDecodeError, RenderError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
