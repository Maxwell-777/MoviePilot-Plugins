# MoviePilot v3 插件仓库

面向 **MoviePilot v3** 的个人插件合集仓库，遵循 MoviePilot v3 官方多插件目录规范（`package.v3.json` + `plugins.v3/` + `frontend.v3/`）。

## 插件一览

| 插件名称 | 插件 ID | 当前版本 | 最低 MP 版本 | 前端形态 | 简介 | 详细文档 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **115网盘批量分享** | `P115BatchShare` | `v1.0.2` | `>=3.2.3` | Vue 3 联邦组件 | 复用 115网盘STRM助手 Cookie，按可配间隔逐个创建永久带密码分享并推送逐条/汇总通知 | [使用文档](plugins.v3/p115batchshare/README.md) |
| **115 云端自动整理** | `Cloud115Organizer` | `v0.1.13` | `>=3.0.0` | Vuetify 原生表单 | 115 云端视频预览、重命名与按番号归档，支持 115 生活事件联动 | [使用文档](plugins.v3/cloud115organizer/README.md) |

## 在 MoviePilot v3 中安装

1. 进入 MoviePilot v3 **插件市场 → 插件仓库管理**。
2. 添加本仓库地址并保存：
   ```text
   https://github.com/Maxwell-777/MoviePilot-Plugins
   ```
3. 刷新插件市场后，搜索对应插件名称点击安装即可。

## 仓库目录规范

```text
.
├── package.v3.json                     # MoviePilot v3 插件市场统一索引（Key 与插件类名严格一致）
├── plugins.v3/                         # 所有 v3 插件后端源码（按插件 ID 小写分目录）
│   ├── p115batchshare/                 # 115网盘批量分享（含 dist/assets 前端编译产物）
│   │   ├── README.md
│   │   ├── pyproject.toml
│   │   ├── __init__.py
│   │   ├── core/
│   │   ├── schemas/
│   │   └── dist/assets/
│   └── cloud115organizer/              # 115 云端自动整理
│       ├── README.md
│       ├── pyproject.toml
│       ├── __init__.py
│       └── ...
├── frontend.v3/                        # 需要自定义 Vue 远程组件的插件前端源码（目录名与 plugins.v3 对应）
│   └── p115batchshare/
├── tests/                              # 自动化测试（仓库级完整性校验 + 按插件隔离的单元测试）
│   ├── test_repo_integrity.py
│   └── p115batchshare/
├── scripts/                            # 仓库校验与 Release 打包工具
│   ├── validate_repo.py
│   └── package_release.py
└── Makefile                            # 本地开发/校验/构建快捷命令
```

## 新增与维护插件约定

1. **后端目录**：新建 `plugins.v3/<plugin_id_lower>/`，包含 `__init__.py`、`pyproject.toml` 与独立 `README.md`，并在 `package.v3.json` 登记对应元数据（顶层 Key 必须与插件类名一致）。
2. **可选 Vue 前端**：如需 Vue 3 远程组件，源码置于 `frontend.v3/<plugin_id_lower>/`，构建产物输出至 `plugins.v3/<plugin_id_lower>/dist/`，并在 `package.v3.json` 中设置 `"release": true`。
3. **测试目录**：仓库通用规范由 `tests/test_repo_integrity.py` 自动覆盖；插件专属单元测试放在 `tests/<plugin_id_lower>/`。

## 本地开发与校验命令

```bash
# 运行仓库规范校验 + Python 语法检查 + 全量单元测试
make check

# 仅运行仓库规范校验（元数据一致性 / 语法 / 前端 CSS 隔离 / 敏感信息防线）
make validate

# 编译所有带 Vue 前端的插件（frontend.v3/*）
make build-frontends

# 为指定插件打包标准 MoviePilot v3 Release 压缩包（输出到 .release-dist/）
make package PLUGIN=P115BatchShare
```
