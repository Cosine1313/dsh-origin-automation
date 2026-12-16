# dsh-origin-automation

DeepSeek Harness 插件：在对话里直接驱动本机 **Origin / OriginPro** 作图。

把 Excel/CSV 数据变成符合 **Nature / ACS / RSC** 规范的期刊图件（PNG/TIFF/PDF/EPS），
同时保存可继续精修的 `.opju` 工程。内置数据体检、缺失值对齐、读回式质量门禁与批量出图。

## 这个仓库是什么

本仓库只托管 **插件市场索引**（DSH 没有中央市场，索引就是一份静态 JSON）：

- `index.json` — 索引本体
- `icons/icon.svg` — 插件图标

在 DSH 里打开「插件 → 发现」，添加索引地址：

```
https://Cosine1313.github.io/dsh-origin-automation/index.json
```

## 安装

从索引页点安装，或直接用包名：

```
plugin_manager  action=install_bundle  target=dsh-origin-automation
plugin_manager  action=set_bundle      target=dsh-origin-automation  enabled=true
```

包本身发布在 npm：<https://www.npmjs.com/package/dsh-origin-automation>

## 前置条件

1. Windows（COM 只在 Windows 上可用），已登录图形会话。
2. 本机装有 Origin / OriginPro（实测 Origin 10.4、OriginPro 2021 9.8）。
3. 一个装了 `pywin32` 与 `numpy` 的 Python 3：

   ```powershell
   py -3 -m pip install pywin32 numpy
   ```

## 提供的工具

| 工具 | 作用 | 启动 Origin |
|---|---|---|
| `origin_doctor` | 静态体检：Origin 路径/版本、可用 Python | 否 |
| `origin_env` | 列出所有 Python 解释器并推荐可用者 | 否 |
| `origin_init` | 生成 spec / demo.csv / batch.json 脚手架 | 否 |
| `origin_plan` | dry-run：解析数据与期刊参数并做数据体检 | 否 |
| `origin_render` | 真出图 + 自动质量门禁 | 是 |
| `origin_batch` | 按 manifest 串行出多张图 | 是 |
| `origin_verify` | 只核验已有 PNG/TIFF 是否达标 | 否 |

另附捆绑技能 `origin-automation`（含 7 个 Python 脚本、期刊预设、spec 参考与排错手册）。

## 安全边界

- 默认**拒绝复用已打开的 Origin 会话**（出图会新建工程，未保存内容会丢）。
- 数据不明确时**不出图**，返回结构化问题交给用户确认。
- 全部计算在本机 COM 里完成，不上传任何数据。

## 许可

`skills/origin-automation/` 内的脚本与文档来自 origin-automation 3.3.0
（MIT，作者 KWH）；本插件对其做 DSH 适配。详见包内 `LICENSE`。
