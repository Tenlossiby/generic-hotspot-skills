# Private 目录说明

`private/` 目录存放**仅限本机**的私有配置，不会进入公开分发包。

## 存放内容

- 飞书 app token、table ID
- 真实客户画像（含人名、公司名）
- 本机路径（下载目录、媒体目录等）
- 用户登录态信息
- 本机运行产物

## 创建本机配置

```bash
# 1. 复制模板
cp -r private.example/ private/

# 2. 编辑配置
# 编辑 private/config.local.yaml — 填入你的路径和配置
# 编辑 private/profiles/my-profile.yaml — 填入你的画像

# 3. 使用
python scripts/hotspot.py process \
  --url "https://..." \
  --profile private/profiles/my-profile.yaml \
  --config private/config.local.yaml
```

## 安全提醒

- `private/` 已加入 .gitignore，不会被 git 追踪
- 发布包时请确保 `private/` 不会被打包
- 不要在文档、示例代码或提交信息中硬编码真实 token
