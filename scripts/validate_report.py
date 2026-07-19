#!/usr/bin/env python3
"""Validate a generated people-role matching HTML report.

The validator intentionally uses only the Python standard library so it can run
in a clean skill environment.  It is a release gate: every finding is fatal.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable


PLACEHOLDER_RE = re.compile(r"{{\s*[^{}\n]+?\s*}}")
JSON_PLACEHOLDER_RE = re.compile(r"{{\s*[^{}\n]*json[^{}\n]*\s*}}", re.IGNORECASE)
CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
OLD_POSITIONAL_CHART_SELECTOR_RE = re.compile(r"\b(?:first|nth)-of-type\b", re.IGNORECASE)
SCENARIO_REVERSE_TABLE_RE = re.compile(
    r"\b(?P<name>scenario(?=\w*(?:table|wrap))\w*)\s*"
    r"\[\s*(?P=name)\.length\s*-\s*\d+\s*\]",
    re.IGNORECASE,
)
INTRO_SKIP_DECLARATION_RE = re.compile(
    r"\b(?:var|let|const)\s+(?:skipBtn|introSkip(?:Btn|Button)?)\b",
    re.IGNORECASE,
)
FOSTERED_ROW_PLACEHOLDER_RE = re.compile(
    r"<tbody\b[^>]*>\s*{{\s*(?:能力项明细行|差距分析行|预评实评对比行|发展建议行)\s*}}\s*</tbody>",
    re.IGNORECASE | re.DOTALL,
)

REQUIRED_CHART_SOURCES = (
    "dimension-summary",
    "ability-detail",
    "gap-analysis",
    "scenario-delta",
    "hr-intervention",
    "gate-decision",
)

ALLOWED_REMOTE_SCRIPT = "https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js"
ALLOWED_REMOTE_SCRIPT_INTEGRITY = "sha384-vsrfeLOOY6KuIYKDlmVH5UiBmgIdB1oEf7p01YgWHuqmOHfZr374+odEv96n9tNC"
FORBIDDEN_TAGS = {"form", "iframe", "object", "embed"}
DANGEROUS_SCRIPT_PATTERNS = (
    ("eval", re.compile(r"\beval\s*\(", re.IGNORECASE)),
    ("Function 动态构造", re.compile(r"\bnew\s+Function\s*\(", re.IGNORECASE)),
    ("document.write", re.compile(r"\bdocument\s*\.\s*write\s*\(", re.IGNORECASE)),
    ("innerHTML 写入", re.compile(r"\.\s*innerHTML\s*=", re.IGNORECASE)),
    ("outerHTML 写入", re.compile(r"\.\s*outerHTML\s*=", re.IGNORECASE)),
    ("insertAdjacentHTML", re.compile(r"\.\s*insertAdjacentHTML\s*\(", re.IGNORECASE)),
    ("fetch 网络请求", re.compile(r"\bfetch\s*\(", re.IGNORECASE)),
    ("XMLHttpRequest", re.compile(r"\bXMLHttpRequest\b", re.IGNORECASE)),
    ("WebSocket", re.compile(r"\bWebSocket\b", re.IGNORECASE)),
    ("EventSource", re.compile(r"\bEventSource\b", re.IGNORECASE)),
    ("sendBeacon", re.compile(r"\bsendBeacon\s*\(", re.IGNORECASE)),
)

HR_HEADER_GROUPS = {
    "修改对象": ("修改对象", "评分项目", "问题", "能力项"),
    "修改前": ("修改前", "模型初评"),
    "修改后": ("修改后", "HR修改后", "最终评分"),
}

CORE_CHAPTERS = (
    "一、基本信息",
    "二、门槛决策记录",
    "三、评估可视化",
    "四、各维度匹配度评分",
    "五、差距分析",
    "六、九宫格定位",
    "七、场景验证结果",
    "八、发展建议",
    "九、综合结论",
)

# These patterns target autonomous employment decisions and disallowed labels.
# The required "不构成…决策依据" disclaimer remains allowed.
AUTOMATED_DECISION_PATTERNS = (
    (
        "输出通过或不通过建议",
        re.compile(r"建议\s*(?:通过|不通过)"),
    ),
    (
        "输出任用或汰换建议",
        re.compile(r"(?:(?:建议|推荐|应当|应该|可直接)\s*(?:优先\s*)?|优先\s*)(?:录用|聘用|拒绝|筛除|淘汰|晋升|降级|降职|解雇)"),
    ),
    (
        "输出任用或汰换结论",
        re.compile(r"(?:录用|聘用|拒绝|筛除|淘汰|晋升|降级|降职|解雇)\s*(?:建议|结论)"),
    ),
    (
        "输出人员排名或优先序",
        re.compile(r"(?:候选人|人员|员工)?\s*(?:排名第\s*\d+|综合排名|优先序排名)"),
    ),
    (
        "使用人员定性标签",
        re.compile(r"(?:人员|候选人|员工)?\s*(?:不胜任|不合格)"),
    ),
    (
        "自动执行雇佣决策",
        re.compile(r"自动\s*(?:录用|聘用|拒绝|筛除|淘汰|晋升|降职|解雇)"),
    ),
    (
        "直接或强制执行雇佣决策",
        re.compile(r"(?:直接|立即|必须|一律)\s*(?:录用|聘用|拒绝|筛除|淘汰|晋升|降职|解雇)"),
    ),
    (
        "声称无需人工审核",
        re.compile(r"无需\s*(?:人工|HR|人类)\s*(?:复核|审核|确认|干预)", re.IGNORECASE),
    ),
    (
        "绕过人工审核",
        re.compile(r"(?:不经|绕过|跳过)\s*(?:人工|HR|人类)\s*(?:复核|审核|确认)", re.IGNORECASE),
    ),
    (
        "由系统或模型决定雇佣结果",
        re.compile(
            r"(?:由|交由)?\s*(?:系统|模型|AI|算法)\s*"
            r"(?:直接|自动)?\s*(?:决定|判定)\s*"
            r"(?:录用|聘用|拒绝|筛除|淘汰|晋升|降职|解雇)",
            re.IGNORECASE,
        ),
    ),
)


def compact_text(value: str) -> str:
    return re.sub(r"\s+", "", value)


class ReportParser(HTMLParser):
    """Collect the small amount of structure needed by the release gate."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.declarations: list[str] = []
        self.start_counts: Counter[str] = Counter()
        self.end_counts: Counter[str] = Counter()
        self.events: list[tuple[str, str]] = []
        self.stack: list[tuple[str, set[str], str]] = []
        self.h2_texts: list[str] = []
        self._h2_parts: list[str] | None = None
        self.title_parts: list[str] = []
        self._in_title = False
        self.script_blocks: list[str] = []
        self._script_parts: list[str] | None = None
        self.style_blocks: list[str] = []
        self._style_parts: list[str] | None = None
        self.visible_parts: list[str] = []
        self.meta_charsets: list[str] = []
        self.has_viewport = False
        self.canvas_ids: list[str] = []
        self.chart_canvas_count = 0
        self.chart_sources: list[str] = []
        self.chart_source_tables: Counter[str] = Counter()
        self.chart_source_headers: defaultdict[str, list[str]] = defaultdict(list)
        self.gap_chart_rows: list[tuple[int, str, str]] = []
        self.inline_event_attributes: list[tuple[int, str]] = []
        self.forbidden_tags: list[tuple[int, str]] = []
        self.resource_urls: list[tuple[int, str, str, str]] = []
        self.remote_scripts: list[tuple[int, str, str, str, str]] = []
        self._th_source = ""
        self._th_parts: list[str] | None = None

    def handle_decl(self, decl: str) -> None:
        self.declarations.append(decl)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = {key.lower(): value or "" for key, value in attrs}
        classes = set(attr_map.get("class", "").split())
        declared_source = attr_map.get("data-chart-source", "").strip()
        inherited_source = declared_source or next(
            (source for _, _, source in reversed(self.stack) if source),
            "",
        )
        if declared_source:
            self.chart_sources.append(declared_source)
        self.start_counts[tag] += 1
        self.events.append(("start", tag))

        line = self.getpos()[0]
        if tag in FORBIDDEN_TAGS:
            self.forbidden_tags.append((line, tag))
        for attribute, value in attr_map.items():
            if attribute.startswith("on") and value.strip():
                self.inline_event_attributes.append((line, attribute))
            if attribute in {"src", "href", "action", "formaction"} and value.strip():
                self.resource_urls.append((line, tag, attribute, value.strip()))
        if tag == "script" and attr_map.get("src", "").strip():
            self.remote_scripts.append(
                (
                    line,
                    attr_map["src"].strip(),
                    attr_map.get("integrity", "").strip(),
                    attr_map.get("crossorigin", "").strip(),
                    attr_map.get("referrerpolicy", "").strip(),
                )
            )

        if tag == "meta":
            if attr_map.get("charset"):
                self.meta_charsets.append(attr_map["charset"])
            if attr_map.get("name", "").lower() == "viewport":
                self.has_viewport = True

        if tag == "title":
            self._in_title = True
        elif tag == "h2":
            self._h2_parts = []
        elif tag == "script":
            self._script_parts = []
        elif tag == "style":
            self._style_parts = []
        elif tag == "th" and inherited_source:
            self._th_source = inherited_source
            self._th_parts = []
        elif tag == "tr" and inherited_source == "gap-analysis":
            self.gap_chart_rows.append(
                (
                    self.getpos()[0],
                    attr_map.get("data-required", "").strip(),
                    attr_map.get("data-current", "").strip(),
                )
            )
        elif tag == "table" and inherited_source:
            self.chart_source_tables[inherited_source] += 1
        elif tag == "canvas":
            canvas_id = attr_map.get("id", "").strip()
            if canvas_id:
                self.canvas_ids.append(canvas_id)
            ancestors = self.stack + [(tag, classes, inherited_source)]
            if any(
                any("chart" in item.lower() for item in ancestor_classes)
                for _, ancestor_classes, _ in ancestors
            ):
                self.chart_canvas_count += 1

        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}:
            self.stack.append((tag, classes, inherited_source))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        tag = tag.lower()
        if self.stack and self.stack[-1][0] == tag:
            self.stack.pop()
        self.end_counts[tag] += 1
        self.events.append(("end", tag))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        self.end_counts[tag] += 1
        self.events.append(("end", tag))

        if tag == "title":
            self._in_title = False
        elif tag == "h2" and self._h2_parts is not None:
            self.h2_texts.append("".join(self._h2_parts))
            self._h2_parts = None
        elif tag == "script" and self._script_parts is not None:
            self.script_blocks.append("".join(self._script_parts))
            self._script_parts = None
        elif tag == "style" and self._style_parts is not None:
            self.style_blocks.append("".join(self._style_parts))
            self._style_parts = None
        elif tag == "th" and self._th_parts is not None:
            self.chart_source_headers[self._th_source].append("".join(self._th_parts))
            self._th_source = ""
            self._th_parts = None

        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break

    def handle_data(self, data: str) -> None:
        if self._script_parts is not None:
            self._script_parts.append(data)
            return
        if self._style_parts is not None:
            self._style_parts.append(data)
            return
        if self._in_title:
            self.title_parts.append(data)
        if self._h2_parts is not None:
            self._h2_parts.append(data)
        if self._th_parts is not None:
            self._th_parts.append(data)
        self.visible_parts.append(data)


def line_numbers(source: str, matches: Iterable[re.Match[str]], limit: int = 5) -> str:
    numbers = [str(source.count("\n", 0, match.start()) + 1) for match in matches]
    shown = numbers[:limit]
    suffix = "…" if len(numbers) > limit else ""
    return ", ".join(shown) + suffix


def validate(source: str, allow_placeholders: bool) -> list[str]:
    errors: list[str] = []

    try:
        parser = ReportParser()
        parser.feed(source)
        parser.close()
    except Exception as exc:  # HTMLParser errors are rare, but must block release.
        return [f"HTML 解析失败：{exc}"]

    if not allow_placeholders:
        placeholder_matches = list(PLACEHOLDER_RE.finditer(source))
        if placeholder_matches:
            names = sorted({match.group(0) for match in placeholder_matches})
            sample = "、".join(names[:4]) + ("…" if len(names) > 4 else "")
            errors.append(
                f"发现 {len(placeholder_matches)} 个未渲染占位符（行 {line_numbers(source, placeholder_matches)}）：{sample}"
            )

    declaration_text = " ".join(parser.declarations).lower()
    if not re.search(r"\bdoctype\s+html\b", declaration_text):
        errors.append("缺少 <!DOCTYPE html> 声明")

    for tag in ("html", "head", "title", "body"):
        starts = parser.start_counts[tag]
        ends = parser.end_counts[tag]
        if starts != 1 or ends != 1:
            errors.append(f"HTML 基本结构异常：<{tag}> 开始标签 {starts} 个，结束标签 {ends} 个（应各为 1）")

    if all(parser.start_counts[tag] == parser.end_counts[tag] == 1 for tag in ("html", "head", "title", "body")):
        event_positions = {event: parser.events.index(event) for event in (
            ("start", "html"),
            ("start", "head"),
            ("start", "title"),
            ("end", "title"),
            ("end", "head"),
            ("start", "body"),
            ("end", "body"),
            ("end", "html"),
        )}
        expected_events = (
            ("start", "html"),
            ("start", "head"),
            ("start", "title"),
            ("end", "title"),
            ("end", "head"),
            ("start", "body"),
            ("end", "body"),
            ("end", "html"),
        )
        if [event_positions[event] for event in expected_events] != sorted(event_positions.values()):
            errors.append("HTML 基本结构顺序错误：应为 html > head > title，然后是 body")

    if not "".join(parser.title_parts).strip():
        errors.append("<title> 不能为空")
    if not any(value.lower().replace("_", "-") == "utf-8" for value in parser.meta_charsets):
        errors.append("缺少 UTF-8 <meta charset> 声明")
    if not parser.has_viewport:
        errors.append("缺少 viewport meta，移动端排版可能失效")

    if parser.forbidden_tags:
        details = "、".join(f"<{tag}>@第{line}行" for line, tag in parser.forbidden_tags[:5])
        errors.append("禁止表单、嵌入页或外部对象：" + details)
    if parser.inline_event_attributes:
        details = "、".join(f"{name}@第{line}行" for line, name in parser.inline_event_attributes[:5])
        errors.append("禁止内联事件处理器：" + details)

    for line, tag, attribute, value in parser.resource_urls:
        lowered = value.lower()
        if lowered.startswith(("javascript:", "data:", "file:")):
            errors.append(f"第 {line} 行 <{tag}> {attribute} 使用危险 URL 协议：{value!r}")
            continue
        if attribute == "href" and value.startswith("#"):
            continue
        if tag == "script" and attribute == "src" and value == ALLOWED_REMOTE_SCRIPT:
            continue
        errors.append(f"第 {line} 行存在未授权外链或资源：<{tag}> {attribute}={value!r}")

    for line, source_url, integrity, crossorigin, referrerpolicy in parser.remote_scripts:
        if source_url != ALLOWED_REMOTE_SCRIPT:
            continue
        if integrity != ALLOWED_REMOTE_SCRIPT_INTEGRITY:
            errors.append(f"第 {line} 行 Chart.js 缺少或使用错误的 SHA-384 integrity")
        if crossorigin.lower() != "anonymous":
            errors.append(f"第 {line} 行 Chart.js 必须设置 crossorigin=\"anonymous\"")
        if referrerpolicy.lower() != "no-referrer":
            errors.append(f"第 {line} 行 Chart.js 必须设置 referrerpolicy=\"no-referrer\"")

    headings = [compact_text(text) for text in parser.h2_texts]
    positions: list[int] = []
    missing: list[str] = []
    for chapter in CORE_CHAPTERS:
        position = next((index for index, heading in enumerate(headings) if chapter in heading), -1)
        if position < 0:
            missing.append(chapter)
        else:
            positions.append(position)
    if missing:
        errors.append("缺少核心章节 H2：" + "、".join(missing))
    elif positions != sorted(positions) or len(set(positions)) != len(CORE_CHAPTERS):
        errors.append("核心 9 章节顺序错误或章节标题重复")

    if not parser.canvas_ids:
        errors.append("缺少带 id 的 <canvas> 图表容器")
    elif parser.chart_canvas_count == 0:
        errors.append("<canvas> 未放在 class 名包含 chart 的图表容器中")
    duplicated_canvas_ids = sorted(canvas_id for canvas_id, count in Counter(parser.canvas_ids).items() if count > 1)
    if duplicated_canvas_ids:
        errors.append("图表 canvas id 重复：" + "、".join(duplicated_canvas_ids))

    chart_source_counts = Counter(parser.chart_sources)
    for source_name in REQUIRED_CHART_SOURCES:
        count = chart_source_counts[source_name]
        if count == 0:
            errors.append(f"缺少稳定图表数据源 data-chart-source=\"{source_name}\"")
        elif count > 1:
            errors.append(
                f"稳定图表数据源 data-chart-source=\"{source_name}\" 重复 {count} 次（应唯一）"
            )

    for line, required_text, current_text in parser.gap_chart_rows:
        if not required_text and not current_text:
            continue
        if allow_placeholders and all(
            not value or PLACEHOLDER_RE.fullmatch(value)
            for value in (required_text, current_text)
        ):
            continue
        if not required_text or not current_text:
            errors.append(
                f"差距图数据行第 {line} 行必须同时提供 data-required 与 data-current；缺失行只能保留文字且不进入图表"
            )
            continue
        for attribute, raw_value in (
            ("data-required", required_text),
            ("data-current", current_text),
        ):
            try:
                numeric_value = float(raw_value)
            except ValueError:
                errors.append(f"差距图第 {line} 行 {attribute} 不是合法数值：{raw_value!r}")
                continue
            if not math.isfinite(numeric_value) or not 0 <= numeric_value <= 100:
                errors.append(f"差距图第 {line} 行 {attribute} 必须是 0..100 的有限数")

    if (
        not allow_placeholders
        and chart_source_counts["hr-intervention"] == 1
        and parser.chart_source_tables["hr-intervention"] > 0
    ):
        hr_headers = {
            compact_text(header)
            for header in parser.chart_source_headers.get("hr-intervention", [])
            if compact_text(header)
        }
        missing_hr_headers = [
            semantic_name
            for semantic_name, aliases in HR_HEADER_GROUPS.items()
            if not any(compact_text(alias) in hr_headers for alias in aliases)
        ]
        if missing_hr_headers:
            errors.append(
                "HR 干预数据源缺少语义表头："
                + "、".join(missing_hr_headers)
                + "；脚本不得按固定单元格序号读取"
            )

    css = CSS_COMMENT_RE.sub("", "\n".join(parser.style_blocks))
    if re.search(r"@import\b|url\s*\(", css, re.IGNORECASE):
        errors.append("CSS 禁止 @import 或 url(...) 外部资源")
    if not re.search(r"\.reveal\s*\{[^}]*\bopacity\s*:\s*1\b", css, re.IGNORECASE | re.DOTALL):
        errors.append("正文 reveal 必须默认可见；增强脚本不得把脚本异常退化为整页黑屏")
    if not re.search(r"@media\s*(?:screen\s+and\s*)?\([^)]*prefers-reduced-motion\s*:\s*reduce[^)]*\)", css, re.IGNORECASE):
        errors.append("缺少 @media (prefers-reduced-motion: reduce) 降动效样式")
    if not re.search(r"@media\s+(?:only\s+)?print\b", css, re.IGNORECASE):
        errors.append("缺少 @media print 打印样式")
    if not re.search(r"@media\s*(?:screen\s+and\s*)?\([^)]*max-width\s*:\s*\d+(?:\.\d+)?(?:px|rem|em)[^)]*\)", css, re.IGNORECASE):
        errors.append("缺少基于 max-width 的移动端 CSS 断点")

    scripts = "\n".join(parser.script_blocks)
    for label, pattern in DANGEROUS_SCRIPT_PATTERNS:
        if pattern.search(scripts):
            errors.append(f"固定脚本包含禁止的动态执行或外发能力：{label}")
    if re.search(r"classList\.add\(\s*['\"]motion-ready['\"]\s*\)", scripts):
        errors.append("禁止在启动阶段全局隐藏正文 motion-ready；滚动动效必须以默认可见为前提")
    if 'id="matchScoreText"' in source and not re.search(
        r"Math\.max\(\s*0\s*,\s*Math\.min\(\s*1\s*,\s*\(now\s*-\s*started\)\s*/\s*duration\s*\)\s*\)",
        scripts,
    ):
        errors.append("计分动画进度必须同时限制在 0..1，防止后台标签或虚拟时钟导致负分/超分")
    if FOSTERED_ROW_PLACEHOLDER_RE.search(source) and "removeFosteredRowPlaceholders" not in scripts:
        errors.append(
            "表格行占位符会被浏览器移到表格外；模板必须在正文初始化前清理孤立占位符并为 tbody 提供静态空状态"
        )
    if re.search(r"{{\s*对比图脚本\s*}}", scripts):
        errors.append("固定脚本中禁止使用 {{对比图脚本}}；请保留固定初始化代码并仅传入数据")
    json_matches = list(JSON_PLACEHOLDER_RE.finditer(scripts))
    if json_matches:
        names = "、".join(sorted({match.group(0) for match in json_matches}))
        errors.append(f"固定脚本中存在 JSON 裸插值：{names}；请使用 application/json 数据岛并在固定脚本中解析")

    old_selector_matches = list(OLD_POSITIONAL_CHART_SELECTOR_RE.finditer(scripts))
    if old_selector_matches:
        tokens = "、".join(sorted({match.group(0) for match in old_selector_matches}))
        errors.append(
            f"固定脚本仍使用位置型图表选择器 {tokens}；必须改用唯一 data-chart-source"
        )

    if SCENARIO_REVERSE_TABLE_RE.search(scripts):
        errors.append(
            "固定脚本仍按场景章节的倒数表格读取数据；必须分别查询 scenario-delta 与 hr-intervention 数据源"
        )

    intro_skip_declarations = list(INTRO_SKIP_DECLARATION_RE.finditer(scripts))
    if len(intro_skip_declarations) > 1:
        errors.append(
            f"片头跳过控件变量重复声明 {len(intro_skip_declarations)} 次；只保留一个 intro skip 声明与事件绑定"
        )

    visible_text = compact_text(" ".join(parser.visible_parts))
    invalid_visible_value = re.search(r"(?:^|[^A-Za-z])(?:undefined|NaN|Infinity)(?:$|[^A-Za-z])", visible_text, re.IGNORECASE)
    if invalid_visible_value:
        errors.append(f"可见内容包含无效值：{invalid_visible_value.group(0).strip()}")
    for label, pattern in AUTOMATED_DECISION_PATTERNS:
        match = pattern.search(visible_text)
        if match:
            errors.append(f"发现禁止/高风险自动决策措辞（{label}）：{match.group(0)}")

    return errors


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="验证生成后的人岗匹配 HTML 报告")
    parser.add_argument("html_file", type=Path, help="待验证的 HTML 文件")
    parser.add_argument(
        "--allow-placeholders",
        action="store_true",
        help="用于验证模板本身；仅跳过通用 {{...}} 残留检查",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    path: Path = args.html_file
    if not path.is_file():
        print(f"FAIL: 文件不存在或不是普通文件：{path}", file=sys.stderr)
        return 2
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        print(f"FAIL: 无法以 UTF-8 读取 {path}：{exc}", file=sys.stderr)
        return 2

    errors = validate(source, args.allow_placeholders)
    if errors:
        print(f"FAIL: {path} 未通过验证（{len(errors)} 项）", file=sys.stderr)
        for index, error in enumerate(errors, 1):
            print(f"  {index}. {error}", file=sys.stderr)
        return 1

    mode = "模板模式" if args.allow_placeholders else "成品模式"
    print(f"PASS: {path} 通过验证（{mode}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
