# generic-hotspot-skills

**行业通用的热点内容处理系统** — 面向任意行业、任意个人 IP。

---

## 重要说明（请先阅读）

### 这是什么？

这是一个 **"人工协助 + Agent 编排"** 的热点内容处理系统。它：

- ✅ 接收微信公众号、小红书、视频号等内容链接
- ✅ 根据你提供的**画像**（行业、IP、受众、风格）生成个性化创作建议
- ✅ 生成 Markdown 和 DOCX 简报
- ✅ 可选写入飞书多维表格或其他目标

### 这不是什么？

- ❌ **不是**全自动爬虫 — 视频号需要用户在已登录微信 PC 中手动播放/下载
- ❌ **不支持**"输入视频号账号名后自动爬取所有视频并生成逐字稿"
- ❌ **不内置**任何平台登录态、cookie 或账号信息
- ❌ **不是**"一键生成爆款内容"的工具 — 所有建议需要人工审核

### 核心竞争力

- **画像驱动**：不同画像对同一内容生成不同建议
- **可追溯**：每条建议都标注了画像 ID、版本、Pipeline 版本和生成时间
- **平台通用**：公众号、小红书、视频号统一进入 `normalized_content.json` 数据模型
- **隐私安全**：真实 token 和客户画像不入公开包

---

## 架构

```
┌──────────────────────────────────────────────────────────┐
│                    scripts/hotspot.py                     │
│                    唯一 CLI 入口                           │
├──────────────────────────────────────────────────────────┤
│  core/              │  adapters/        │  profiles/     │
│  ├─ platform.py     │  ├─ feishu/       │  画像模板       │
│  ├─ normalizer.py   │  ├─ wechat_channels/             │
│  ├─ suggest.py      │  ├─ wechat_article/              │
│  ├─ doc_generator.py│  └─ xiaohongshu/                 │
│  ├─ payload.py      │                                   │
│  ├─ profile.py      │  config/                          │
│  └─ models.py       │  示例配置                          │
│                      │                                   │
│  private/ (本机)      │  private.example/                │
│  真实配置和画像        │  模板                            │
└──────────────────────────────────────────────────────────┘
```

### 明确职责边界

| 模块 | 职责 | 不负责 |
|------|------|--------|
| `core/normalizer.py` | 所有平台内容统一为 `normalized_content.json` | 实际下载、爬取 |
| `core/suggest.py` | 根据画像生成建议 prompt（由 Agent 调用 LLM） | 实际调用 LLM |
| `core/doc_generator.py` | 生成 MD/DOCX 和统一落库 payload | 写入外部系统 |
| `adapters/feishu/` | 通用飞书落库适配器 | 某张特定飞书表 |
| `adapters/wechat_channels/` | 视频号人工下载流程指引、文件归档 | 自动下载视频 |
| `scripts/hotspot.py` | 路由、调度、状态管理、幂等控制 | 内容提取 |

---

## 数据模型

所有内容经过 `normalized_content.json` 统一中间格式：

```json
{
  "task_id": "稳定且可追踪的ID",
  "source_url": "原始链接",
  "canonical_url": "规范化链接",
  "platform": "wechat_article | xiaohongshu | wechat_channels | ...",
  "title": "...",
  "author": "...",
  "raw_content": "...",
  "transcript": "...",
  "content_hash": "SHA-256",
  "profile_id": "...",
  "profile_version": "...",
  "pipeline_version": "2.1.4",
  "generated_at": "...",
  "processing_status": "..."
}
```

---

## 快速开始

### 安装

```bash
# 解压
unzip generic-hotspot-skills.zip
cd generic-hotspot-skills

# 创建虚拟环境（推荐）
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 安装依赖
pip install -r requirements.txt
```

### 创建你的画像

```bash
# 复制示例画像
cp profiles/profile.example.yaml private/profiles/my-profile.yaml

# 编辑画像文件，填入你的：
# - 行业、角色、个人IP定位
# - 目标受众和痛点
# - 内容风格和禁区
# - 关注主题和竞品
```

### 配置目标（飞书等）

```bash
# 复制配置模板
cp private.example/config.local.yaml.example private/config.local.yaml
cp config/destinations.example.yaml private/destinations.yaml

# 编辑 destinations.yaml，填入飞书 Base token 和 table ID
```

### 使用

```bash
# 处理公众号/小红书文章（由 Agent 完成内容提取）
python scripts/hotspot.py process \
  --url "https://mp.weixin.qq.com/s/xxx" \
  --profile private/profiles/my-profile.yaml \
  --config private/config.local.yaml

# 处理视频号转录（需先手动下载视频并转录）
python scripts/hotspot.py process-transcript \
  --transcript "path/to/transcript.json" \
  --source-url "https://channels.weixin.qq.com/..." \
  --profile private/profiles/my-profile.yaml \
  --config private/config.local.yaml

# 查询任务状态
python scripts/hotspot.py status --task-id ghs-xxxx
```

### 视频号工作流

```
视频号链接
  → 运行 process 命令（创建任务 + 显示手动操作指引）
  → 用户在微信 PC 手动播放视频
  → 下载器捕获视频文件
  → 运行转录（需要 faster-whisper + ffmpeg）
  → 人工确认"下载文件 ↔ 原始链接"对应关系
  → 运行 process-transcript 继续
  → 生成建议和文档
```

---

## 当前支持的平台

| 平台 | 状态 | 说明 |
|------|------|------|
| 微信公众号 | ✅ 支持 | 需 moore-wechat-article-downloader |
| 小红书 | ✅ 支持 | 需 xiaohongshu-skills（元数据需登录态） |
| 微信视频号 | ⚠️ 需人工配合 | 需手动播放 + 下载器 + 转录 |
| 抖音 | 🔄 框架支持 | 需 yt-dlp 或 viral-content-miner |
| B站 | 🔄 框架支持 | 需 yt-dlp |
| YouTube | 🔄 框架支持 | 需 yt-dlp |

---

## 外部前置条件

- Python 3.10+
- python-docx, PyYAML
- （可选）faster-whisper + ffmpeg — 用于本地视频转录
- （可选）lark-cli — 用于飞书写入
- （视频号）微信 PC 客户端 + 第三方下载器
- （公众号）moore-wechat-article-downloader skill
- （小红书）xiaohongshu-skills（需已登录）

---

## 安全与隐私

- **发布包只包含 `*.example.yaml/json`** — 不含任何真实 token
- **可执行代码不内置任何真实 token 或 Base ID**
- **私有配置通过显式文件路径传入**
- **`private/` 目录已 .gitignore，不得打包发布**
- **不要在文档中把真实 token 当作示例写进去**

---

## 运行测试

```bash
# 运行全部测试
python -m pytest tests/ -v

# 运行特定测试
python -m pytest tests/test_platform.py -v
python -m pytest tests/test_compliance.py -v
```

---

## 项目结构

```
generic-hotspot-skills/
├── core/                  # 通用内容处理引擎
│   ├── models.py          # 统一数据模型
│   ├── platform.py        # URL 平台识别
│   ├── normalizer.py      # 内容标准化
│   ├── profile.py         # 画像加载和验证
│   ├── suggest.py         # 画像驱动建议生成
│   ├── doc_generator.py   # MD/DOCX 生成
│   └── payload.py         # 统一落库 payload
├── adapters/              # 外部平台适配器
│   ├── feishu/            # 飞书通用适配器
│   ├── wechat_channels/   # 视频号（人工协助）
│   ├── wechat_article/    # 公众号接口
│   └── xiaohongshu/       # 小红书接口
├── profiles/              # 画像模板
│   └── profile.example.yaml
├── config/                # 配置模板
│   └── destinations.example.yaml
├── private.example/       # 私有配置模板
├── scripts/
│   └── hotspot.py         # 唯一 CLI 入口
├── tests/                 # 测试套件
├── references/            # 参考文档
├── README.md              # 本文件
├── MIGRATION.md           # 迁移指南
└── .gitignore
```

---

## 版本说明

本项目使用两条彼此独立的版本线：

- **公开发布版本：`0.1.0`** — 用于 GitHub Release、安装包和用户反馈。
- **内部流水线版本：`2.1.4`** — 写入生成结果与追踪元数据，用于复现具体处理逻辑。

公开版本 `0.1.0` 基于内部流水线 `2.1.4`。后续公开版本与流水线版本可以分别演进，不要求数字保持一致。

---

## 作者与署名

本项目最初由 [Tenlossiby](https://github.com/Tenlossiby) 创建并维护。

根据 MIT License，复制、修改或再分发本项目及其实质性部分时，须保留 `LICENSE` 中原始版权声明与许可声明。

---

## License

MIT License — Copyright (c) 2026 Tenlossiby
