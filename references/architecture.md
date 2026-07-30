# 架构说明

## 数据流

```
输入 URL
    │
    ▼
[platform.py] 平台识别 + URL 规范化
    │
    ├── 公众号/小红书 ──→ Agent 提取内容 ──┐
    │                                       │
    └── 视频号 ──→ 人工下载 ──→ 转录 ──────┤
                                            │
                                            ▼
                              [normalizer.py] → normalized_content.json
                                            │
                                            ▼
                              [profile.py] 加载画像
                                            │
                                            ▼
                              [suggest.py] 生成建议 prompt
                                            │
                                            ▼
                              Agent (LLM) 生成建议
                                            │
                                            ▼
                              [doc_generator.py] → MD / DOCX
                              [payload.py] → 统一 payload
                                            │
                                    ┌───────┴───────┐
                                    ▼               ▼
                            [adapters/feishu]   本地文件
                            写入飞书 Base
```

## 核心设计决策

### 1. 画像驱动 (Profile-Driven)

所有建议生成以画像为唯一依据。不同画像对同一内容生成不同建议。

### 2. 统一中间格式 (Normalized Content)

所有平台的内容先转换为 `normalized_content.json`，再进入下游流程。
这确保了：
- 统一的字段和 schema
- 可追溯的内容哈希
- 幂等的任务 ID

### 3. 显式外部写入 (Explicit Landing)

默认只生成本地文件。写入飞书等外部系统必须通过 `--land` 显式触发。
这避免了意外修改生产数据。

### 4. 幂等性 (Idempotency)

基于 `content_hash` 的去重：同一内容不会重复建议生成或落库。
状态通过 `state.json` 追踪，支持中断后恢复。

### 5. 人工协助 (Human-in-the-loop)

视频号流程必须人工确认"下载文件 ↔ 原始链接"的对应关系。
系统不会基于下载顺序自动关联。
