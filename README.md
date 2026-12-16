# dsh-origin-automation

DeepSeek Harness 插件：在对话里直接驱动本机 **Origin / OriginPro** 作图。

把 Excel/CSV 数据变成符合 **Nature / ACS / RSC** 规范的期刊图件（PNG/TIFF/PDF/EPS），
同时保存可继续精修的 `.opju` 工程。内置数据体检、缺失值对齐、读回式质量门禁与批量出图。

这是 `origin-automation`（WorkBuddy skill，作者 KWH，MIT）的 DSH 移植版：Python 脚本
原样保留（COM 驱动、期刊预设、读回门禁），外面套一层原生工具，模型在对话里直接调用。

## 这个仓库是什么

本仓库托管 **插件市场索引**（DSH 没有中央市场，索引就是一份静态 JSON）：

- `index.json` — 索引本体
- `icons/icon.svg` — 插件图标

插件包本体发布在 npm：`dsh-origin-automation`。

## 安装

### 从索引安装

在 DSH 里打开「插件 → 发现」，添加索引地址：

```
https://cdn.jsdelivr.net/gh/Cosine1313/dsh-origin-automation@main/index.json
```

找到 **Origin 自动作图**，点安装。

> 用 jsDelivr 镜像 GitHub 仓库，不需要开 GitHub Pages，推仓库即生效。

### 直接按包名安装

```
plugin_manager  action=install_bundle  target=dsh-origin-automation
plugin_manager  action=set_bundle      target=dsh-origin-automation  enabled=true
```

`install_bundle` 只装包，必须再 `set_bundle enabled=true` 才会真正挂载。

## 前置条件

1. Windows（COM 只在 Windows 上可用），已登录图形会话。
2. 本机装有 Origin / OriginPro（实测 Origin 10.4、OriginPro 2021 9.8）。
3. 一个装了 `pywin32` 与 `numpy` 的 Python 3：

```powershell
py -3 -m pip install pywin32 numpy
```

多 Python 机器先跑 `origin_env` 看推荐解释器，必要时在插件 config 里写 `pythonPath`。

## 工具

| 工具 | 作用 | 启动 Origin |
|---|---|---|
| `origin_doctor` | 静态体检：Origin 路径/版本、可用 Python | 否 |
| `origin_env` | 列出所有 Python 解释器并推荐可用者 | 否 |
| `origin_init` | 生成 `.spec`、`demo.csv`、`batch.json` 脚手架 | 否 |
| `origin_plan` | dry-run：解析数据/spec/期刊/尺寸并做数据体检 | 否 |
| `origin_render` | 真出图 + 自动质量门禁 | 是 |
| `origin_batch` | 按 manifest 串行出多张图，共用一个会话 | 是 |
| `origin_verify` | 只核验已有 PNG/TIFF 是否满足期刊要求 | 否 |

同时注册 bundled skill `origin-automation`（含期刊预设、spec 语法、排错手册）。

## 典型用法

```
origin_doctor
origin_init   dir=origin-work
origin_plan   data=origin-work/demo.csv spec=origin-work/Fig1.spec
origin_render data=origin-work/demo.csv spec=origin-work/Fig1.spec
```

产物落在 `<out>/<project>/<fig_id>/`：`.opju`、`.png`、`.tif`、`.pdf`、`.eps`、`.spec`、
`.spec.json`、`.qa.json`，以及 `_data/<fig_id>.data.csv` 数据快照。

## 安全边界

- 默认**拒绝复用已打开的 Origin 会话**（出图会新建工程，未保存内容会丢），需显式 `reuse: true`。
- 数据不明确（多工作表、首列非数值、轴标题缺单位、Mean/SD 表尾行等）时**不出图**，返回
  结构化问题，由 `ask_user_question` 逐条问用户，再用 `answers` 回传。
- 全部计算在本机 COM 内完成，不上传任何数据。

## 许可

Python 脚本与技能文档来自 origin-automation 3.3.0（MIT，作者 KWH），本仓库做 DSH 适配。
