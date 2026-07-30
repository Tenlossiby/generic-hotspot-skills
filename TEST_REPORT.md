# 测试报告 — generic-hotspot-skills

**公开版本**: 0.1.0
**内部流水线版本**: 2.1.4
**最近验证时间**: 2026-07-31
**Python 版本**: 3.13.5
**测试框架**: pytest 9.0.2
**结果**: 132 passed, 1 skipped

---

## 测试覆盖

| 类别 | 测试数 |
|------|--------|
| 平台识别 + URL 规范化 | 11 |
| NormalizedContent schema | 8 |
| 视频号不自动关联 | 4 |
| 画像驱动建议 | 6 |
| 画像导入/学习 | 10 |
| 文档生成 + E2E | 8 |
| 飞书适配器 | 12 |
| P0 修复验证 | 18 |
| Context Profile 灵活性 | 15 |
| finalize 严格校验 | 6 |
| 视频号归属确认 | 2 |
| 飞书幂等键 | 6 |
| 隐私过滤 | 6 |
| 发布包合规 | 3 |
| 画像快照 | (v2.1.4: 完整 round-trip) |

---

## 测试命令

```bash
cd generic-hotspot-skills
python -m pytest tests/ -v
```

---

## 安装包验证

- 成功构建 `generic_hotspot_skills-0.1.0-py3-none-any.whl`
- Wheel 中包含 `scripts/__init__.py` 与 `scripts/hotspot.py`
- 安装后 `hotspot --help` 可正常运行
- 隐私合规测试会实际拦截已知历史标记与硬编码凭据候选，不再使用无条件通过的断言

---

## 仍需手动验证

| 事项 | 原因 |
|------|------|
| 真实飞书 Base 写入 | 需 lark-cli + 飞书登录态 |
| 公众号/小红书内容提取 | 需平台登录态 |
| 视频号完整流程 | 需微信 PC + 下载器 + ffmpeg |
| faster-whisper 转录 | 需安装 faster-whisper |
| 环境变量真实解析 | 需设置 FEISHU_* 环境变量 |
| 大批量处理 | 需真实内容和链接 |
