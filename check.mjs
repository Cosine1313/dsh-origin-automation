#!/usr/bin/env node
/**
 * 发布前自检：用第一个可用的 Python 3 跑离线回归测试，再校验包结构。
 *
 * 为什么需要它：`prepublishOnly` 里直接写 `python ...` 在 Windows 上会踩到
 * Microsoft Store 的 python.exe 占位程序（存在但什么都不做），导致"测试通过"
 * 的假象。这里逐个试候选解释器，确认退出码为 0 才算过。
 *
 * 用法：node check.mjs
 */
import { spawnSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.dirname(fileURLToPath(import.meta.url))
const TEST = path.join(ROOT, 'skills', 'origin-automation', 'tests', 'test_offline.py')

/** 候选解释器：Windows 优先 py -3（绕开 Store 占位程序），其余平台用 python3/python。 */
const CANDIDATES =
  process.platform === 'win32'
    ? [['py', ['-3']], ['python3', []], ['python', []]]
    : [['python3', []], ['python', []]]

let failures = 0

function ok(message) {
  console.log(`  [PASS] ${message}`)
}
function bad(message) {
  failures += 1
  console.log(`  [FAIL] ${message}`)
}

console.log('1) 包结构')
const manifest = JSON.parse(readFileSync(path.join(ROOT, 'package.json'), 'utf8'))

for (const file of ['index.js', 'cordis.patch.yml', 'icon.svg', 'LICENSE', 'README.md']) {
  if (existsSync(path.join(ROOT, file))) ok(file)
  else bad(`缺少必需文件 ${file}`)
}
if (manifest.private === true) bad('package.json 仍是 private:true，无法发布')
else ok('未标记 private')
if (manifest.dsh?.bundle?.patch) ok(`dsh.bundle.patch = ${manifest.dsh.bundle.patch}`)
else bad('package.json 缺少 dsh.bundle.patch')
if (manifest.engines?.dsh) ok(`engines.dsh = ${manifest.engines.dsh}`)
else bad('package.json 缺少 engines.dsh')
for (const [field, value] of Object.entries({
  author: manifest.author,
  homepage: manifest.homepage,
  repository: manifest.repository?.url,
})) {
  if (typeof value === 'string' && value.includes('<YOUR')) bad(`${field} 仍是占位符：${value}`)
}

console.log('2) 无本地构建产物')
if (existsSync(path.join(ROOT, 'node_modules'))) bad('包内存在 node_modules')
else ok('无 node_modules')

console.log('3) 离线回归测试')
let python = null
for (const [command, prefix] of CANDIDATES) {
  const probe = spawnSync(command, [...prefix, '-c', 'import sys; print(sys.version_info[0])'], {
    encoding: 'utf8',
  })
  if (probe.status === 0 && probe.stdout.trim() === '3') {
    python = { command, prefix }
    break
  }
}
if (!python) {
  bad('找不到可用的 Python 3（离线测试需要它；请安装 Python 3 或改用 py -3）')
} else {
  ok(`解释器：${python.command} ${python.prefix.join(' ')}`.trim())
  const run = spawnSync(python.command, [...python.prefix, TEST], {
    cwd: ROOT,
    encoding: 'utf8',
    // 不写 __pycache__：跑一次测试就会留下 .pyc，npm pack 会把它们一起打包
    env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' },
  })
  if (run.status === 0) {
    const summary = (run.stderr || '').trim().split('\n').filter(Boolean).pop() ?? 'ok'
    ok(`test_offline.py → ${summary}`)
  } else {
    bad(`test_offline.py 失败（exit ${run.status}）`)
    console.log((run.stderr || run.stdout || '').trim())
  }
}

console.log('')
if (failures > 0) {
  console.log(`FAILED: ${failures} 项未通过，先修好再发布。`)
  process.exit(1)
}
console.log('OK: 包结构与离线测试均通过。')
