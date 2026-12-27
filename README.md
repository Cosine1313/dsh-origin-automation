# dsh-origin-automation

在 DeepSeek Harness 里直接驱动本机 **Origin / OriginPro** 作图：把 Excel/CSV 数据变成符合
Nature / ACS / RSC 规范的期刊图件（PNG/TIFF/PDF/EPS），同时保存可继续精修的 `.opju` 工程。

这是 `origin-automation`（WorkBuddy skill，作者 KWH，MIT 许可）的 DSH 移植版：
Python 脚本原样保留（COM 驱动、期刊预设、读回式门禁），外面套一层原生工具，
让模型在对话里直接调用，不必自己拼命令行。

已发布到 npm：**`dsh-origin-automation@1.1.1`**

## 组成

| 部分 | 说明 |
|---|---|
| `index.js` | 宿主插件：注册 7 个原生工具 + 1 个 bundled skill |
| `skills/origin-automation/` | skill 正文、7 个 Python 脚本、期刊/spec/排错参考资料、离线测试 |
| `cordis.patch.yml` | bundle 挂载行 |

## 工具

| 工具 | 作用 | 启动 Origin |
|---|---|---|
| `origin_doctor` | 静态体检：Origin 路径/版本、装了 pywin32+numpy 的 Python | 否 |
| `origin_env` | 列出本机所有 Python 解释器并推荐可用者 | 否 |
| `origin_init` | 生成 `<name>.spec`、`demo.csv`、`batch.json` 脚手架 | 否 |
| `origin_plan` | dry-run：解析数据/spec/期刊/尺寸/dpi 并做数据体检 | 否 |
| `origin_render` | 真出图 + 自动质量门禁 | 是 |
| `origin_batch` | 按 manifest 串行出多张图，共用一个会话 | 是 |
| `origin_verify` | 只核验已有 PNG/TIFF 是否满足期刊要求 | 否 |

## 工程留痕提示词（模型指导）

1.1.0 起，两个真正驱动 Origin 出图的工具 `origin_render`、`origin_batch` 通过 DSH 原生
ToolGuidance 共享一条基础系统提示：**作图前，应把本次作图所用的原始数据原样保留，
并把从原始数据得到实际绘图结果所需的全部数据处理过程一并保存在最终交付的 `.opju` 工程里，
使处理步骤在工程内可追溯、可复现；当前操作做不到时，必须明确说明缺少什么。**
其余 5 个工具不挂这条提示。只要 `origin_render` 或 `origin_batch` 对当前 agent 可用，
该 section 就会出现在模型请求的系统提示中（每个模型步骤一次），随工具被限制、隐藏、卸载而自动隐显；
它不进入工具参数、返回结果、聊天消息或产物，也不影响未经过 DSH 的直接 CLI 调用。

> **这是对模型的要求，不是对产物的保证。** 当前版本的 Python/COM 出图脚本仍然只把选列、
> 规整后的最终绘图数据写进新建的绘图工作簿，原始数据文件、处理逻辑与旁路记录都留在 `.opju` 之外；
> 质量门禁也不核对工程内是否留有原始数据或处理步骤。因此 1.1.0 的 `.opju` 内容与 1.0.4 相同，
> 不会因为这条提示词自动变得可独立追溯。真正的工程内留痕需要后续执行层改造与真机验证。

## 前置条件

1. Windows（COM 只在 Windows 上可用），已登录图形会话。
2. 本机装有 Origin / OriginPro（实测 Origin 10.4、OriginPro 2021 9.8）。
3. 一个装了 `pywin32` 与 `numpy` 的 Python 3。
   多 Python 机器上先跑 `origin_env` 看推荐路径，必要时在插件 config 里写 `pythonPath`。

```powershell
py -3 -m pip install pywin32 numpy
```

## 安装

已发布到 npm：<https://www.npmjs.com/package/dsh-origin-automation>

### 从 npm 安装（推荐）

```
plugin_manager  action=install_bundle  target=dsh-origin-automation@1.1.1
plugin_manager  action=set_bundle      target=dsh-origin-automation  enabled=true
```

### 从市场索引安装（图形界面）

DSH 没有中央市场，索引就是一份 JSON。把索引地址加进 DSH，即可浏览并安装：

1. 打开「插件 → 发现」，在索引源里添加：

   ```
   https://cdn.jsdelivr.net/gh/Cosine1313/dsh-origin-automation@main/index.json
   ```

2. 找到 **DSH Origin 自动作图**，点安装。

> 索引源是一个静态 JSON，放在 GitHub 仓库根目录即可。上面用的是 jsDelivr 镜像
> （不需要开 GitHub Pages，改完推仓库就生效）。索引里的安装源就是 npm，所以两种
> 方式装到的是同一个包。

### 从本地目录安装（开发用）

本地目录安装是链接，改完重载即可：

```
plugin_manager  action=install_bundle  target=<本目录绝对路径>
plugin_manager  action=set_bundle      target=dsh-origin-automation  enabled=true
```

注意两点：

- `install_bundle` 只把包装进 `node_modules` 与 `dependencies`，**不会**自动进
  `dsh.profile.bundles`；必须再跑一次 `set_bundle enabled=true` 才会真正挂载。
  对已安装的包再跑 `install_bundle` 只会回 `already-installed`。
- 安装时如果 pnpm 输出 `Packages: -N`（依赖被削减），说明它动了 profile 的依赖树，
  可能会把别的插件挤掉。装完检查 `profiles/<profile>/package.json` 的
  `dsh.profile.bundles` 条目数，少了就把被挤掉的包重新 `install_bundle` 回来。

装好后新会话的工具目录里会出现上面 7 个工具，技能目录里出现 `origin-automation`。
当前会话如果已经打开，重载插件或开新会话即可看到。

## 典型用法

```
origin_doctor
origin_init   dir=origin-work
origin_plan   data=origin-work/demo.csv spec=origin-work/Fig1.spec
origin_render data=origin-work/demo.csv spec=origin-work/Fig1.spec
```

产物落在 `<out>/<project>/<fig_id>/`：`.opju`（精修真源）、`.png`、`.tif`、`.pdf`、`.eps`、
`.spec`、`.spec.json`、`.qa.json`，以及 `_data/<fig_id>.data.csv` 数据快照。

## 安全边界

- **按实例判定**是否复用 Origin，而不是「有没有 Origin64.exe」：Dispatch 后出现新 PID
  就是全新实例，直接可用；附加到已有实例时，若无可见窗口（后台残留的 `-Embedding`
  COM 服务器）则安全接管，若有可见窗口（用户正开着）则默认拒绝，需显式 `reuse: true`
  才覆盖。这样既不会清掉未保存工程，也不会被一个用户看不见的残留进程永久堵死。
- 数据不明确（多工作表、首列非数值、轴标题缺单位、出现 Mean/SD 表尾行等）时**不出图**，
  返回结构化问题，由 `ask_user_question` 逐条问用户，再用 `answers` 回传。
- 全部计算在本机 COM 里完成，不上传任何数据。
- 页面尺寸写入会临时关掉 Origin 的 `@PHKAR`（保持宽高比）开关，写完立即恢复默认 1；
  导出按**读回的真实页面宽**缩放，避免 Origin 夹取页面后把导出图整体放大。

## 配置

```yaml
- id: origin-automation
  name: dsh-origin-automation
  config:
    pythonPath: 'D:\app\python\python.exe'   # 可选：指定解释器
    originExe: 'D:\app\origin\Origin64.exe'  # 可选：指定 Origin 可执行文件
```

## 许可

`skills/origin-automation/` 内的脚本与文档来自 origin-automation 3.3.0（MIT，作者 KWH），
本仓库对其做 DSH 适配。见 `skills/origin-automation/LICENSE`。
