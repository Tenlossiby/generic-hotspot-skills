---
name: generic-hotspot-skills
description: |
  行业通用的热点内容处理系统。支持无画像/部分画像/导入学习/对话学习的渐进式画像模式。
  处理公众号/小红书/视频号内容，生成个性化分析和创作建议。
---

# generic-hotspot-skills v2.1.4

行业通用、可渐进学习的热点内容处理 Skill。

## 触发场景

- 提供公众号/小红书/视频号链接，要求分析热点
- 提供视频转录文件，需要生成内容建议
- 要求从工作流/Skill 文档学习画像
- 要求生成个性化内容创作建议

## 主流程

```
链接 → 平台识别 → 标准化 → Agent提取内容 → LLM建议 → finalize → 文档 → 可选落库
                          ↓
                   effective_profile.json (画像快照，自动保存和复现)
```

## 核心原则

1. **画像完全可选** — 无画像也可进行通用分析
2. **人工协助** — 视频号需用户手动下载，系统不自动爬取
3. **显式确认** — 写入飞书必须 `--land --confirm`
4. **隐私优先** — 不执行导入的脚本，不读取敏感文件
5. **可追溯** — 每条建议带 source_fingerprint、content_hash、profile_snapshot_hash
6. **可复现** — 画像快照确保 finalize 使用与 suggestion 完全相同的画像

## 四种画像模式

| 模式 | 命令 | 个性化程度 |
|------|------|-----------|
| 无画像 | `process --url "..."` | none |
| 部分画像 | `process --url "..." --profile my.yaml` | partial |
| 导入学习 | `process --url "..." --learn-from "SKILL.md"` | learned |
| 对话学习 | `profile propose --from "..."` | session_inference |

## 隐私边界

- 真实 token/Base ID 通过 `private/` 或环境变量注入
- 导入只读文本文件，不执行脚本
- 忽略 .env, token, private, node_modules 等敏感文件
- 候选画像需用户显式 `profile accept` 才生效
- 发布包不含真实配置、客户数据或本机路径

## 详细文档

详见 `README.md`、`references/architecture.md`
