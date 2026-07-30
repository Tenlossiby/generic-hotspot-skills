# Changelog

## Public release v0.1.0 (2026-07-31)

首个公开发布版本，基于内部流水线 `2.1.4`。

- 统一公众号、小红书、视频号等来源的内容标准化流程
- 支持画像驱动的内容分析与创作建议
- 保存画像快照、来源指纹和内容哈希，支持结果复现
- 支持 Markdown、DOCX 与可配置目标输出
- 提供脱敏示例配置、测试、迁移文档和 MIT License

## Internal pipeline history

## v2.1.4 (2026-07-30)

- 完整画像快照：profile snapshot 保存并恢复所有 ContextProfile 字段
- profile_resolution.json 包含 snapshot 路径和哈希
- Suggestion.from_dict() 确保所有字段完整传入 finalize
- 版本全线统一为 2.1.4
- 新增 round-trip fidelity 集成测试
- 新增 ZIP 解压验证测试

## v2.1.3 (2026-07-30)

- effective_profile.json 完全可重建：snapshot 包含完整 persistent fields + session overlay
- finalize 从 snapshot 恢复画像，不依赖重复传 --profile/--context/--learn-from
- profile_from_snapshot() 可恢复等价有效的 ContextProfile
- 配置加载阶段 update 策略抛 ValueError 硬拒绝
- 全面清理公开包中的旧个人信息
- 版本统一为 2.1.3
- 新增 CLI 集成测试（真实 process → finalize 闭环）

## v2.1.2 (2026-07-30)

- 发布包全面去个人化
- 有效画像快照（effective_profile.json）
- finalize 严格校验 7 字段
- 统一 payload 构建入口
- update 策略硬拒绝
- 新增 LICENSE (MIT)

## v2.1.1 (2026-07-30)

- session overlay 进入 prompt 和 resolution
- --learn-from session-only vs accepted_learning 分离
- finalize 一致性校验
- 视频号 --confirm-association
- 隐私过滤加强

## v2.1.0 (2026-07-29)

- source_fingerprint 替代 content_hash 做任务去重
- ContextProfile 全可选字段
- ProfileLearner 只读导入
- finalize 命令分离
