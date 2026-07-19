# HTML 报告输入契约

`scripts/render_report.py` 只接受本契约的 JSON 对象。除 `评估日期` 和 `生成时间` 可由渲染器自动生成外，模板中的其他标量字段和七个顶层数组都必须显式提供。证据缺失时填 `材料未提供`、`待核验`、`未进行` 或 `N/A`，不得省略字段或猜测值。

## 顶层结构

```json
{
  "fields": {},
  "ability_items": [],
  "gap_items": [],
  "scenario_questions": [],
  "scenario_deltas": [],
  "hr_interventions": [],
  "development_actions": [],
  "focus_items": []
}
```

## `fields`

文本字段：

```text
员工姓名 员工工号 当前岗位 目标岗位 评估日期 生成时间
材料清单 材料完整度 流程完成阶段
核心证据1 核心证据2 核心证据3
核心差距1 核心差距2 核心差距3
匹配度等级 匹配度结论 硬性判定 经验判定 绩效判定
绩效等级 绩效依据 九宫格名称 潜力等级 潜力置信度 发展策略
场景编号 场景名称 场景类型 场景关联职责 场景考察能力 场景背景 场景验证完整度 场景验证结论
门槛1判定 门槛1去向 门槛2状态 门槛2判定 门槛2去向 门槛2详情 门槛3判定 门槛3去向
综合结论建议 综合结论简述 综合结论 审计留痕
```

数值字段只接受 `0..100` 的有限数或合法的 `N/A`：

```text
W1 W2 W3 W4
硬性得分 专业得分 经验得分 绩效得分
硬性加权 专业加权 经验加权 绩效加权 匹配度总分
达标数 待验数 部分数 未体现数 九宫格编号
门槛1阈值 门槛3阈值 场景验证总分
```

状态字段：

```text
综合结论色 门槛1判定色 门槛2判定色 门槛3判定色: pass | warn | fail
场景验证显示类 对比图显示类: "" | is-hidden
```

四维权重合计必须为 100。有分数的维度必须同时提供权重和加权分；得分为 `N/A` 时加权分也必须为 `N/A`。

## 数组项

`ability_items`：

```json
{"name":"能力项","required":"岗位要求","evidence":"个人证据或缺失说明","status":"met|verify|partial|missing","score":80}
```

`status=missing` 时 `score` 必须为 `0`。

`gap_items`：

```json
{"name":"差距项","required":"岗位要求","current":"当前证据","level":"critical|moderate|minor","impact":"影响说明","required_score":90,"current_score":60}
```

`required_score` 与 `current_score` 可同时省略；不得只提供其中一个。

`scenario_questions`：

```json
{"question":"开放问题","abilities":"关联能力","feedback":"实际反馈或当前阶段状态","weight":50,"model_score":"N/A","hr_score":"N/A","final_score":"N/A"}
```

数组非空时权重合计必须为 100。`final_score` 必须全部为 `N/A` 或全部为数值。

`scenario_deltas`：

```json
{"question":"问题1","estimate_min":60,"estimate_max":75,"actual":70,"note":"差异说明"}
```

`阶段4` 未进行时使用空数组。未提供预估区间时可同时省略 `estimate_min` 与 `estimate_max`，但 `actual` 必须是实际分数。

`hr_interventions`：

```json
{"stage":"阶段4","target":"问题2评分","before":72,"after":76,"reason":"修改理由","editor":"HRBP-01","time":"2026-07-19 14:30"}
```

未发生人工调整时使用空数组，不得生成空记录。

`development_actions`：

```json
{"gap":"对应差距","action":"可复核的发展行动","type":"证据补充|场景验证|发展建议","period":"3–6个月"}
```

`focus_items` 是非空字符串数组：

```json
["需补充的证据或待复核事项。"]
```

## 数组与模板片段映射

以下占位符属于渲染器内部接口，不应由输入 JSON 直接提供 HTML：

```text
ability_items       -> {{能力项明细行}}
gap_items           -> {{差距分析行}}
scenario_questions  -> {{场景问题与反馈卡}}
scenario_deltas     -> {{预评实评对比行}}
hr_interventions    -> {{HR干预留痕内容}}
development_actions -> {{发展建议行}}
focus_items         -> {{重点关注项}}
```

只允许 `scripts/render_report.py` 将数组转换为上述片段；输入文本会统一进行 HTML 转义。

## 渲染与发布

```bash
python3 scripts/render_report.py input.json output.html
```

命令始终使用 Skill 内置模板并自动运行发布校验，不提供绕过验证或替换任意模板的参数。
