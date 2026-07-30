# 迁移指南

## 从旧系统迁移到 generic-hotspot-skills v2.1.4

### 概述

generic-hotspot-skills 统一了热点内容处理流程：链接识别、内容标准化、画像驱动建议、文档生成、可选飞书落库。

### 旧架构 vs 新架构

```
旧：三套独立 Skill，各自硬编码行业/人设/Base token
新：统一 pipeline，画像驱动，配置化目标
```

### 迁移步骤

#### Step 1: 安装

```bash
unzip generic-hotspot-skills-v2.1.4.zip
cd generic-hotspot-skills
pip install -r requirements.txt
```

#### Step 2: 创建画像

```bash
cp profiles/profile.example.yaml private/profiles/my-profile.yaml
# 编辑填入行业、受众、风格等信息（所有字段可选）
```

#### Step 3: 配置目标

```bash
cp config/destinations.example.yaml private/destinations.yaml
# 填入真实的 base_token 和 table_id（支持 ${ENV_VAR} 环境变量）
```

#### Step 4: 配置本地环境

```bash
cp private.example/config.local.yaml.example private/config.local.yaml
```

#### Step 5: 测试

```bash
python -m pytest tests/ -v
```

#### Step 6: 使用

```bash
# 无画像（通用分析）
python scripts/hotspot.py process --url "https://mp.weixin.qq.com/s/xxx"

# 有画像
python scripts/hotspot.py process --url "..." --profile private/profiles/my-profile.yaml

# 临时上下文
python scripts/hotspot.py process --url "..." --context "我是教育博主，受众是家长"

# 视频号（需人工确认归属）
python scripts/hotspot.py process-transcript \
  --transcript video.transcript.json \
  --source-url "https://channels.weixin.qq.com/..." \
  --confirm-association

# 提交建议并生成文档
python scripts/hotspot.py finalize \
  --content outputs/<tid>/normalized_content.json \
  --suggestion outputs/<tid>/suggestion.json
```

### 关键变化

| 方面 | 旧系统 | v2.1.4 |
|------|-------|--------|
| 画像 | 硬编码行业/人设 | ContextProfile，所有字段可选 |
| 配置 | 真实 token 在代码中 | 环境变量或 private/ 目录 |
| 建议 | 固定行业导向 | 画像驱动，支持 n/partial/learned/explicit |
| 落库 | 直接写入特定 Base | 通用适配器，destination 可配置 |
| 幂等 | 无持久化 | source_fingerprint + LandLedger |

### 常见问题

**Q: 旧数据能迁移吗？**
A: 旧 batch/transcript 格式需转换为 normalized_content.json。详见 `references/normalized_content_schema.md`。

**Q: 飞书表需要重建吗？**
A: 字段名已通用化。建议新建表或在旧表中添加新字段（来源指纹、幂等键等）。

**Q: 能与旧系统并行运行吗？**
A: 可以。使用不同的 state_dir 和飞书表即可。
