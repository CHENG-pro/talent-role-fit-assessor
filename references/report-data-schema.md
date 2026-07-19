# 报告数据与渲染安全契约

本契约适用于 `assets/评估报告HTML模板.html` 到最终 HTML 的数据渲染。生成器必须先做类型和范围校验，再按下列上下文编码；最终文件必须通过发布校验。

## 占位符上下文

| 上下文 | 规则 |
| --- | --- |
| HTML 文本 | 必须 HTML escape `& < > " '`；不允许把用户文本当作 HTML。 |
| HTML 属性 | 仅接受经校验的枚举值，并做属性编码；禁止拼接 `style` 和 `on*` 事件属性。 |
| 可重复 HTML 行/卡片 | 由固定渲染函数逐字段编码后生成；不接受任意 HTML 片段。 |
| URL | 仅允许预置的 HTTPS 资源；禁止 `javascript:`、`data:` 和用户可控的脚本 URL。 |
| JavaScript/图表数据 | 不得在可执行脚本中出现 `{{...}}`、`{{对比图脚本}}` 或 `{{*JSON}}`。现有模板的固定 JS 只读取已转义的 DOM 文本和按本契约校验的 `data-*` 属性；不得把用户文本或占位符插入脚本。若后续增加 JSON 数据岛，必须用 `json.dumps` 序列化、将 `<` 转为 `\u003c`，并仅由固定 JS 读取 `textContent` 后 `JSON.parse`。 |

## 布尔值与状态 class allowlist

布尔值在数据层必须是 `true/false`。渲染层只可映射为空 class 或 `is-hidden`，不得把 `display:none` 等 CSS 字符串作为数据传入。

| 用途 | 允许值 |
| --- | --- |
| 显隐 | `""`, `is-hidden` |
| 页头状态 | `badge-pass`, `badge-info`, `badge-warn`, `badge-fail` |
| 判定文本 | `pass`, `warn`, `fail` |
| 分数条 | `fill-high`, `fill-mid`, `fill-low` |
| 差距程度 | `gap-critical`, `gap-moderate`, `gap-minor` |

禁止把颜色字符串、多个 class、引号、空格或其他 CSS token 写入上述字段。

## 数值约束

- 维度分、总分、场景分、门槛值、百分比：有限数，范围 `0..100`，最多 2 位小数。
- 权重：每项 `0..100`，合计必须为 `100`（允许浮点误差 `0.01`）。
- 加权分：必须由已校验的分数与权重重新计算，不信任输入中的派生值。
- 能力项/问题/干预次数：非负整数。九宫格编号：整数 `1..9`。
- 图表 `labels` 与 `data` 数组长度必须一致；分数图数值仍须满足 `0..100`，不得包含 `NaN`/`Infinity`。

## 稳定图表数据源

每个来源容器必须在模板和成品 DOM 中各出现一次，属性值由模板固定，不得来自用户输入或占位符。图表脚本只能按完整属性选择器读取来源：

```js
document.querySelector('[data-chart-source="dimension-summary"]')
```

禁止依赖 `.table-wrap:first-of-type`、`.table-wrap:nth-of-type(...)`、`children[n]`、场景章节的倒数第一/第二张表或其他 DOM 位置。来源缺失、重复、表头不完整或行数据无效时，显示该图表的文字摘要，不得换读相邻表格。

| `data-chart-source` | 固定语义与读取规则 |
| --- | --- |
| `dimension-summary` | 四维汇总表。每个数据行提供稳定的维度名称、权重与得分；推荐在行上使用 `data-dimension`、`data-weight`、`data-score`，数值均按本契约校验。 |
| `ability-detail` | 专业能力明细表。每行提供能力名称、判定与得分；行上 `data-status` 只接受固定枚举 `met`、`verify`、`partial`、`missing`，不得通过模糊文本匹配猜测。 |
| `gap-analysis` | 差距明细表。只有同时存在合法 `data-required` 与 `data-current` 的行才可进入双端连接图，二者均为 `0..100` 有限数。缺任一属性时保留文字表格，但从图表数据中排除。 |
| `scenario-delta` | 预评估与实际反馈表。推荐每行提供 `data-estimate-min`、`data-estimate-max`、`data-actual`；必须满足 `0 <= min <= max <= 100` 且实际分为 `0..100`。 |
| `hr-intervention` | HR 人工调整来源。发生人工调整时输出表格，并通过语义表头建立列索引，不得使用固定单元格序号；表格至少能识别“修改对象”“修改前”“修改后”三组语义。未发生或尚未进入阶段4时，容器保留且写明“未发生人工调整 / 阶段未进行”，不得伪造空记录。 |
| `gate-decision` | 门槛决策表。每行提供阶段、实际值、参考线与状态；无数值的人工审核阶段保留 `N/A`，不得绘制为 0。 |

差距图不得从“5 年以上”“明显差距”“部分具备”等文本抽取数字，也不得用 50、65 等默认值补齐端点。若业务需要绘制差距桥，应由生成器在数据层完成量表归一化并显式输出 `data-required` / `data-current`，报告脚本只消费已校验结果。

存在 HR 调整表时，先对 `<th>` 文本做去首尾空白和连续空白折叠，再按下列固定别名组匹配：修改对象组接受“修改对象 / 评分项目 / 问题 / 能力项”，修改前组接受“修改前 / 模型初评”，修改后组接受“修改后 / HR修改后 / 最终评分”。每组至少命中一个完整表头；任一组缺失时，人工干预图必须降级为文字摘要，不得把“预评估 vs 实际反馈”表误当作 HR 表。容器中没有表格时，验证器将其视为“未发生人工调整”，报告正文必须明确当前阶段状态。

模板中的可重复行可保留 `{{...行}}` 占位符，但六个 `data-chart-source` 容器必须是模板固定结构。模板模式校验不会把行占位符当作缺失数据，也不会允许来源容器缺失或重复。

## 生成后验证

```bash
python3 scripts/validate_report.py path/to/generated-report.html
```

模板本身可用下列命令检查；该参数仅跳过普通占位符残留，不跳过脚本安全或其他结构检查。

```bash
python3 scripts/validate_report.py --allow-placeholders assets/评估报告HTML模板.html
```

退出码为 `0` 时才可发布；`1` 表示报告未通过规则，`2` 表示文件读取/参数错误。
