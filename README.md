# talent-role-fit-assessor

一个 [Claude Code Skill](https://docs.claude.com/en/docs/claude-code/skills)，用于人岗匹配多源评估。

基于员工简历、工作成果、绩效材料、岗位要求与场景反馈，以门槛式工作流生成证据可追溯的人岗匹配度、差距、九宫格与场景验证辅助报告。

## 适用场景

- HRBP 人才盘点、人岗匹配
- 岗位要求对照、场景化考察
- 多人证据对照

## 重要声明

所有分数、等级与参考线只描述当前材料中的证据一致度，不自动作出录用、晋升、淘汰或候选人排序决定。最终流程状态以"达到参考线 / 低于参考线 / 供人工复核"等中性方式表达。

## 安装

将本目录放入 Claude Code 的 skills 路径下：

```bash
# 个人 skill 目录
cp -r talent-role-fit-assessor ~/.claude/skills/

# 或项目级 skill 目录
cp -r talent-role-fit-assessor ./.claude/skills/
```

## 使用

在 Claude Code 中触发，例如：

```
帮我做一次人才盘点，材料是 ...
```

详细触发词与工作流见 [`SKILL.md`](./SKILL.md)。

## 目录结构

```
talent-role-fit-assessor/
├── SKILL.md                    # Skill 定义与触发词
├── references/                 # 评估框架、九宫格、门槛流程、数据契约等
├── assets/                     # 报告 HTML 模板、场景问题模板
├── scripts/                    # 渲染与验证脚本
└── agents/                     # 多 agent 协作配置
```

## License

未指定。如需引用或商用，请先联系作者。
