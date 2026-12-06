# MoviePilot v3 插件：115网盘批量分享 (P115BatchShare)

专为 **MoviePilot v3 (`>=3.2.3`)** 打造的 115 网盘批量永久分享插件，自动复用 **115网盘STRM助手 (`P115StrmHelper`)** 的 Cookie，通过可视化 115 目录选择器选中目标网盘目录后，按可配置间隔（默认 3 分钟）逐个创建**永久有效且带 4 位提取码**的分享链接，每成功一个立即通过 MoviePilot 通知推送，全部完成后再将所有链接合并汇总下发。

## 核心特性

- **自动复用 Cookie**：优先读取已安装的 `115网盘STRM助手` (`P115StrmHelper`) 配置中的 `cookies`（兼容 v3 虚拟分身），也支持可选填备用 Cookie。
- **可视化 115 目录浏览器**：内置 Vue 3 远程组件目录选择器，可直接逐级点击浏览 115 网盘目录（如 `/影视/电视剧/港剧`）并预览目录下的媒体文件夹。
- **永久有效 + 4 位提取码**：调用 115 `share/send` + `share/updateshare`（`share_duration=-1`），支持留空自动使用随机 4 位密码或填写固定 4 位自定义密码。
- **防风控可配间隔**：默认每 3 分钟分享 1 个资源（支持自由修改，第 1 个立即分享，最后 1 个完成后不空等），后台可随时安全停止。
- **逐条通知 + 完成汇总**：每分享成功 1 个立即下发单条 MP 通知；全部选中文件夹处理完成后，合并所有成功链接发送汇总通知（超长自动分片防截断）。
- **跳过已分享 & 断点续传**：自动持久化已分享资源记录，支持重跑跳过、一键复制全部链接、重发汇总通知或清空历史重跑。

## 目录结构

```text
.
├── package.v3.json                        # MoviePilot v3 插件市场索引
├── plugins.v3/
│   └── p115batchshare/
│       ├── __init__.py                    # v3 插件入口 (_PluginBase)
│       ├── pyproject.toml                 # v3 依赖声明 (p115client==0.0.9.7.8.3)
│       ├── core/                          # Cookie 复用、115 API 封装、后台调度引擎
│       ├── schemas/                       # Pydantic 请求/响应模型
│       └── dist/assets/                   # Vue 3 Module Federation 编译产物
├── frontend.v3/
│   └── p115batchshare/                    # Vue 3 + Vuetify 3 前端源码
└── tests/                                 # 单元测试
```

## 安装方式

### 方式一：通过 MoviePilot v3 插件市场安装（推荐）
1. 将本仓库推送至你的 GitHub 仓库（确保包含 `package.v3.json` 及 `plugins.v3/p115batchshare/dist/assets/`）。
2. 在 MoviePilot v3 中进入 **插件市场 → 插件仓库管理**，添加本仓库地址。
3. 在插件市场搜索 **115网盘批量分享** 并安装。

### 方式二：本地手动安装
将 `plugins.v3/p115batchshare` 目录直接复制到 MoviePilot v3 的插件目录（或挂载到 `PLUGIN_LOCAL_REPO_PATHS`），重载插件即可。

## 前端构建与测试

```bash
# 编译 Vue 3 远程组件（产物输出到 plugins.v3/p115batchshare/dist/）
cd frontend.v3/p115batchshare
npm install
npm run build

# 运行单元测试
cd ../..
python3 -m unittest discover -s tests -v
```
