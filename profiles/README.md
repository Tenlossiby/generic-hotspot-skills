# Profile 画像说明

## 什么是画像？

画像是整个系统的核心配置。它定义了：

- **你是谁**：行业、角色、个人IP定位
- **你的受众**：目标人群、痛点、需求
- **你的风格**：内容形式、语言风格、禁区
- **你的目标**：业务目标、差异化定位

系统根据画像生成**个性化的**热点内容建议。不同画像对同一内容会产生**不同的**建议。

## 如何使用？

1. 复制 `profile.example.yaml`：
   ```bash
   cp profiles/profile.example.yaml private/profiles/my-profile.yaml
   ```

2. 编辑 `my-profile.yaml`：
   - 填入你的行业、个人IP信息
   - 定义目标受众和内容风格
   - 设置关注主题和竞品
   - 保存（不要提交到公开仓库）

3. 使用：
   ```bash
   python scripts/hotspot.py process --url "..." --profile private/profiles/my-profile.yaml
   ```

## 画像版本

画像支持版本管理。当修改画像后，建议更新 `profile_version`。
这样可以追溯到"这条建议基于哪个版本的画像生成的"。

## 隐私说明

- 真实画像文件应放在 `private/` 目录（已 .gitignore）
- 不要将包含真实客户信息的画像提交到公开仓库
- 示例画像仅包含通用占位信息
