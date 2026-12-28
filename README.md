# 宏观情绪监测看板（板块 1–6 自动更新版）

包含 6 大板块完整历史数据与交互图表的单页整合网站，支持 **GitHub Actions 每日自动更新 + GitHub Pages 免费托管**。

## 文件结构
- `index.html`：网站首页（整合板块 1–6，按 `1`–`6` 键或点击顶部导航切换）
- `blocks/`：6 个板块的独立 HTML 看板
- `scripts/update_all.py`：每日自动抓取最新公开数据并重新打包 `index.html` 的脚本（单源失败自动保留旧缓存）
- `.github/workflows/daily_update.yml`：每天北京时间 **08:00**（UTC `00:00`）自动运行，支持手动点击运行
- `data/last_update.json`：最近一次更新的时间与各板块状态日志

## 上传与开启自动更新（只需一次）

1. **上传文件到你的 GitHub 仓库**
   - 解压本压缩包，打开仓库页面，点击 **`uploading an existing file`**（或 **`Add file` → `Upload files`**），把文件夹里的 `index.html`、`README.md`、`blocks/`、`data/`、`scripts/` 拖进去并点击 **`Commit changes`**。
   - **重要提示**：网页拖拽有时会跳过以点开头的隐藏文件夹 `.github/`。上传完后请确认仓库里能看到 `.github/workflows/daily_update.yml`；如果没看到，点击 **`Add file` → `Create new file`**，文件名直接输入：
     `.github/workflows/daily_update.yml`
     把本压缩包里该文件的内容粘贴进去并提交即可。

2. **打开 GitHub Actions 写入权限**
   - 进入仓库 **`Settings` → `Actions` → `General`**
   - 拉到最下方 **Workflow permissions**，勾选 **`Read and write permissions`** → 点 **`Save`**。

3. **开启 GitHub Pages 固定网址**
   - 进入仓库 **`Settings` → `Pages`**
   - **Build and deployment → Source** 选择 **`Deploy from a branch`**
   - **Branch** 选择 **`main`**、目录选择 **`/ (root)`** → 点 **`Save`**。
   - 等约 1 分钟刷新页面，顶部会出现你的固定网址：`https://<你的用户名>.github.io/<仓库名>/`

4. **验证首次自动更新**
   - 打开仓库顶部 **`Actions`** → 左侧点 **`Daily Macro Sentiment Update`** → 右侧点 **`Run workflow`** 手动触发一次。
   - 跑绿后，以后每天北京时间 **08:00** 就会自动更新最新数据并发布到你的网址！

> 注：板块五（48 个中国商品期货宽度与跨市场相关性）当前保留已验证缓存，后续如需每日重算 48 品种数据，可按需接入新浪财经/Yahoo 增量脚本。
