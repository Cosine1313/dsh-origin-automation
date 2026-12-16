# 发布清单

把 `dsh-origin-automation` 发出去，让陌生人能装。两条腿：**npm 包**（装的是包本身）
+ **市场索引**（告诉 DSH 的「发现」页有这个插件）。只发 npm 别人也能装，只是要自己
知道包名；只发索引则安装时会去 npm 找，找不到就失败。

## 0. 一次性准备

- npm 账号：<https://www.npmjs.com/signup>，然后本机 `npm login`（会存到 `~/.npmrc`）。
- GitHub 账号（用于托管索引与仓库，可选但建议）。
- 确认包名没被占：`npm view dsh-origin-automation version`。当前返回 404，说明可用。

## 1. 把占位符换成真实信息

`package.json` 里有三处占位符，自检会拦住它们：

| 字段 | 换成 |
|---|---|
| `author` | 你的名字或 `名字 <邮箱>` |
| `homepage` | `https://github.com/<你>/dsh-origin-automation#readme` |
| `repository.url` / `bugs.url` | 同上仓库地址 |

```powershell
# 例
npm pkg set author="张三 <zhangsan@example.com>"
npm pkg set homepage="https://github.com/zhangsan/dsh-origin-automation#readme"
npm pkg set repository.url="git+https://github.com/zhangsan/dsh-origin-automation.git"
npm pkg set bugs.url="https://github.com/zhangsan/dsh-origin-automation/issues"
```

## 2. 自检

```powershell
node check.mjs
```

它做三件事：包结构检查（必需文件、`dsh.bundle.patch`、`engines.dsh`、占位符）、
确认没有 `node_modules`、跑离线回归测试。全绿才继续。

离线测试用的是 `py -3`（不是 `python`——Windows 上 `python` 常是 Microsoft Store
的占位程序，存在但什么都不做）。

## 3. 打包并验证 tarball

```powershell
npm pack
node tools/verify-tarball.mjs dsh-origin-automation-1.0.0.tgz
```

`verify-tarball.mjs` 在临时目录解包，用假 ctx 加载 `index.js`，确认 7 个工具 + 1 个
skill 注册成功、disposer 能全释放、缺服务时不崩。它还会查不该进包的东西
（`.pyc`、`publish/`）。

**注意**：`files` 白名单存在时 `.npmignore` 会被忽略，所以排除规则写在 `files` 里
（`scripts/*.py` 而不是 `scripts`）。跑测试会生成 `__pycache__`，`check.mjs` 已用
`PYTHONDONTWRITEBYTECODE=1` 避免。

## 4. 发布到 npm

```powershell
npm publish --access public
```

无 scope 的包默认 public，但显式写出来更清楚。发布后验证：

```powershell
npm view dsh-origin-automation version
```

`prepublishOnly` 会自动再跑一遍 `check`，所以占位符没改或测试挂了都发不出去。

## 5. 发布市场索引

索引是一个静态 JSON，托管在任意 HTTPS 静态主机上。**最省事的是 jsDelivr 镜像
GitHub 仓库**——不用开 GitHub Pages、不用 gh-pages 分支，把文件推到仓库 `main`
就生效：

```powershell
node publish/build-index.mjs `
  --base-url https://cdn.jsdelivr.net/gh/Cosine1313/dsh-origin-automation@main `
  --github Cosine1313 `
  --author "Cosine13"
```

产物在 `publish/site/`：`index.json` + `icons/icon.svg`。把这两个东西按原相对
位置放进仓库根（`index.json` 在根、图标在 `icons/icon.svg`），确认能直接访问：

```
https://cdn.jsdelivr.net/gh/Cosine1313/dsh-origin-automation@main/index.json
```

如果确实开了 GitHub Pages，把 `--base-url` 换成
`https://cosine1313.github.io/dsh-origin-automation` 也可以，两条路产出的索引等价。

`build-index.mjs` 会用 DSH 自带的 `parseMarketIndex` 校验索引（通过 Electron 的
Node 调用 `publish/validate-index.mjs`）。要单独验：

```powershell
$env:ELECTRON_RUN_AS_NODE='1'
& 'D:\app\Deepseek Harness\DeepSeek Harness.exe' publish\validate-index.mjs `
    publish\site\index.json https://cdn.jsdelivr.net/gh/Cosine1313/dsh-origin-automation@main/index.json
```

索引里 `icon` 用相对路径 `icons/icon.svg`，按索引 URL 解析，所以图标必须和
`index.json` 一起发布。

## 6. 换版本时

1. `npm version patch|minor|major`（同时改 `package.json` 与打 tag）
2. 重跑第 2、3 步
3. `npm publish`
4. 重跑第 5 步生成新索引——`versions[]` 里必须有新版本，且 `publishTimestamp`
   要真实（用 `--timestamp $(date +%s)` 或让脚本取当前时间）
5. 推送索引站点

> 用 jsDelivr 时「推送」就是 `git push` 到 GitHub 仓库；jsDelivr 有缓存，
> 新版本号通常几分钟内可见，急用可访问
> `https://purge.jsdelivr.net/gh/Cosine1313/dsh-origin-automation@main/index.json` 刷新。

索引的 `versions` 数组可以保留历史版本，DSH 会按版本降序展示；只列最新一个也能用，
但用户没法回退。

## 7. 验收（当成陌生人）

在**干净的 profile** 里装一次，不要用开发时的 link：

```
plugin_manager  action=install_bundle  target=dsh-origin-automation@<版本>
```

装完开新会话，确认：

- 工具目录出现 `origin_doctor` / `origin_env` / `origin_init` / `origin_plan` /
  `origin_render` / `origin_batch` / `origin_verify`
- 技能目录出现 `origin-automation`
- `origin_doctor` 能报出 Origin 路径与 Python

## 常见坑

| 现象 | 原因 |
|---|---|
| `npm publish` 报 `private` | `package.json` 还有 `"private": true` |
| `check.mjs` 报占位符 | 第 1 步没做完 |
| 装完工具不出现 | 只 `install_bundle` 没 `set_bundle enabled=true`，或没进 `dsh.profile.bundles` |
| 索引校验失败 `title` | `title` 必须是对象且含 `en` 键 |
| 索引里图标不显示 | 图标没跟 `index.json` 一起发布，或用了 http |
| pnpm 装完别的插件消失 | 见 README「安装」小节的 `Packages: -N` 说明 |
| `origin_render` 报已有 Origin 会话 | 有 Origin 开着；先保存关闭，或显式 `reuse: true` |
