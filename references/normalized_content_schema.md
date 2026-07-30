# NormalizedContent Schema

所有平台内容的标准中间格式。

## 完整 Schema

```json
{
  "task_id": "ghs-<sha256_prefix>",
  "source_url": "https://...",
  "canonical_url": "https://...",
  "platform": "wechat_article|xiaohongshu|wechat_channels|douyin|bilibili|youtube|other",
  "source_content_id": "平台内容ID",
  "title": "内容标题",
  "author": "作者",
  "published_at": "ISO 8601",
  "captured_at": "ISO 8601",
  "raw_content": "原始正文（图文类）",
  "transcript": "逐字稿（视频类）",
  "media_path": "本地媒体文件路径",
  "content_hash": "SHA-256 hex",
  "evidence": [],
  "processing_status": "pending|extracting|extracted|needs_human_association|associated|transcribing|transcribed|analyzing|done|failed|skipped",
  "profile_id": "画像ID",
  "profile_version": "画像版本",
  "pipeline_version": "2.1.4",
  "generated_at": "ISO 8601",
  "key_metrics": {"like": 0, "comment": 0, ...},
  "content_type": "article|note|video",
  "duration_seconds": 0.0,
  "tags": [],
  "error_message": ""
}
```

## 字段说明

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| task_id | string | ✅ | 稳定可追踪的任务 ID，格式 `ghs-<16hex>` |
| source_url | string | ✅ | 原始内容链接 |
| canonical_url | string | ✅ | 规范化链接（去除追踪参数） |
| platform | enum | ✅ | 来源平台 |
| content_hash | string | ✅ | raw_content + transcript 的 SHA-256 |
| profile_id | string | ✅ | 使用的画像 ID |
| profile_version | string | ✅ | 画像版本 |
| pipeline_version | string | ✅ | Pipeline 版本（当前 2.1.4） |
| generated_at | string | ✅ | 生成时间 ISO 8601 |

## 平台映射

| 平台 | content_type | 主要填充字段 |
|------|-------------|-------------|
| wechat_article | article | raw_content |
| xiaohongshu | note | raw_content |
| wechat_channels | video | transcript, media_path |
| douyin | video | transcript |
| bilibili | video | transcript |
