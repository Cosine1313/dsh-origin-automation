/**
 * dsh-origin-automation —— 在 DeepSeek Harness 里直接驱动本机 Origin/OriginPro 作图。
 *
 * 宿主插件（Host-only bundle）：注册一组原生工具 + 一个 bundled skill。
 * 所有重活都在 skills/origin-automation/scripts/ 的 Python 脚本里（COM 驱动 Origin），
 * 这里只负责：找解释器、拼命令行、跑进程、解析 --json 结果、把结果投影成模型可读内容。
 */

import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import fs from 'node:fs'
import fsp from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

/** Loader 诊断用的插件名。 */
export const name = 'origin-automation'

/** 依赖的宿主服务：工具注册表（skills 服务按需软取，缺失不影响激活）。 */
export const inject = ['tools', 'skills']

const PLUGIN_DIR = path.dirname(fileURLToPath(import.meta.url))
const SKILL_DIR = path.join(PLUGIN_DIR, 'skills', 'origin-automation')
const KIT = path.join(SKILL_DIR, 'scripts', 'origin_kit.py')

const EXIT_OK = 0
const EXIT_ARG = 1
const EXIT_PLOT = 2
const EXIT_ENV = 3
const EXIT_BATCH = 4
const EXIT_CONFIRM = 5

const STAGE_LABEL = {
  prepare: '参数/数据',
  session: '会话保护',
  env: '环境',
  figure: '出图',
}

const TIMEOUT_PLOT_MS = 900_000
const TIMEOUT_PROBE_MS = 25_000
const TIMEOUT_LIGHT_MS = 120_000

const PROJECT_TRACEABILITY_PROMPT = [
  '【Origin 工程留痕｜基础要求】',
  '每次在 Origin 中作图前，必须把本次作图所用的原始数据，以及从原始数据得到实际绘图结果所需的全部数据处理过程，都保存在最终交付的 Origin 工程文件（.opju）里。',
  '原始数据必须原样保留，不得用清洗、转换或计算后的数据代替；所有会影响图形结果的处理步骤都必须在工程内可追溯、可复现，不能只留在外部脚本、临时文件或对话中。',
  '如果当前操作做不到，必须明确说明缺少什么，不得把“已提示”当作“已做到”。',
].join('\n')

const PROJECT_TRACEABILITY_GUIDANCE = Object.freeze({
  section: 'origin-automation:project-traceability',
  order: 'TOOL_REPORT',
  text: PROJECT_TRACEABILITY_PROMPT,
})

// ---------------------------------------------------------------------------
// 解释器探测
// ---------------------------------------------------------------------------

/** @type {Promise<{exe: string, prefixArgs: string[], version?: string}> | null} */
let pythonPromise = null

function pythonCandidates(config) {
  const out = []
  const push = (exe, prefixArgs = []) => {
    if (typeof exe !== 'string' || exe.trim() === '') return
    if (!out.some((c) => c.exe.toLowerCase() === exe.toLowerCase() && c.prefixArgs.join(' ') === prefixArgs.join(' '))) {
      out.push({ exe, prefixArgs })
    }
  }

  push(config?.pythonPath)
  push(process.env.ORIGIN_PYTHON)

  // py 启动器：`py -3` 会挑最新 3.x，是这台机器上最稳的入口。
  const pyLauncher = path.join(process.env.SystemRoot ?? 'C:\\Windows', 'py.exe')
  if (fs.existsSync(pyLauncher)) push(pyLauncher, ['-3'])

  const localAppData = process.env.LOCALAPPDATA
  if (localAppData) {
    const root = path.join(localAppData, 'Programs', 'Python')
    for (const entry of safeReaddir(root)) {
      if (/^Python3/i.test(entry)) push(path.join(root, entry, 'python.exe'))
    }
  }
  for (const driveRoot of ['C:\\', 'D:\\']) {
    for (const entry of safeReaddir(driveRoot)) {
      if (/^Python3/i.test(entry)) push(path.join(driveRoot, entry, 'python.exe'))
    }
    for (const entry of safeReaddir(path.join(driveRoot, 'Program Files'))) {
      if (/^Python3/i.test(entry)) push(path.join(driveRoot, 'Program Files', entry, 'python.exe'))
    }
  }
  push('python')
  return out
}

function safeReaddir(dir) {
  try {
    return fs.readdirSync(dir)
  } catch {
    return []
  }
}

const PROBE_CODE = 'import sys,win32com.client,numpy;print(sys.executable)'

async function probePython(config) {
  const tried = []
  for (const candidate of pythonCandidates(config)) {
    const result = await runProcess(candidate.exe, [...candidate.prefixArgs, '-c', PROBE_CODE], {
      timeoutMs: TIMEOUT_PROBE_MS,
    })
    if (result.code === 0) {
      const exe = (result.stdout.trim().split(/\r?\n/).pop() ?? '').trim()
      return { exe: exe || candidate.exe, prefixArgs: [], tried }
    }
    tried.push({ exe: candidate.exe, error: (result.stderr || result.error || `exit ${result.code}`).trim().slice(0, 200) })
  }
  return { exe: null, prefixArgs: [], tried }
}

function resolvePython(config) {
  if (pythonPromise === null) {
    pythonPromise = probePython(config).catch((error) => {
      pythonPromise = null
      throw error
    })
  }
  return pythonPromise
}

// ---------------------------------------------------------------------------
// 进程执行
// ---------------------------------------------------------------------------

/**
 * 跑一个子进程并收集输出。超时或取消时杀掉进程树。
 * @returns {Promise<{code: number|null, stdout: string, stderr: string, timedOut: boolean, aborted: boolean, error?: string}>}
 */
function runProcess(exe, args, { cwd, env, timeoutMs = TIMEOUT_LIGHT_MS, signal } = {}) {
  return new Promise((resolve) => {
    let child
    try {
      child = spawn(exe, args, {
        cwd,
        env: { ...process.env, ...env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
        windowsHide: true,
        stdio: ['ignore', 'pipe', 'pipe'],
      })
    } catch (error) {
      resolve({ code: null, stdout: '', stderr: '', timedOut: false, aborted: false, error: errorMessage(error) })
      return
    }

    let stdout = ''
    let stderr = ''
    let timedOut = false
    let aborted = false
    let settled = false

    const finish = (payload) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      if (signal) signal.removeEventListener('abort', onAbort)
      resolve(payload)
    }

    child.stdout?.setEncoding('utf8')
    child.stderr?.setEncoding('utf8')
    child.stdout?.on('data', (chunk) => {
      stdout += chunk
      if (stdout.length > 4_000_000) stdout = stdout.slice(-2_000_000)
    })
    child.stderr?.on('data', (chunk) => {
      stderr += chunk
      if (stderr.length > 1_000_000) stderr = stderr.slice(-500_000)
    })

    const killTree = () => {
      if (child.pid === undefined) return
      try {
        if (process.platform === 'win32') {
          spawn('taskkill', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' })
        } else {
          child.kill('SIGKILL')
        }
      } catch {
        /* 已经退出 */
      }
    }

    const timer = setTimeout(() => {
      timedOut = true
      killTree()
    }, timeoutMs)

    const onAbort = () => {
      aborted = true
      killTree()
    }
    if (signal) {
      if (signal.aborted) onAbort()
      else signal.addEventListener('abort', onAbort, { once: true })
    }

    child.on('error', (error) => {
      finish({ code: null, stdout, stderr, timedOut, aborted, error: errorMessage(error) })
    })
    child.on('close', (code) => {
      finish({ code, stdout, stderr, timedOut, aborted })
    })
  })
}

function errorMessage(error) {
  if (error instanceof Error) return error.message
  return String(error)
}

// ---------------------------------------------------------------------------
// 结果解析
// ---------------------------------------------------------------------------

/** origin_kit.py --json 的 stdout 只应有一个 JSON 对象；这里容忍前后杂音。 */
function parseJsonLoose(text) {
  const trimmed = (text ?? '').trim()
  if (trimmed === '') return undefined
  try {
    return JSON.parse(trimmed)
  } catch {
    /* 继续尝试 */
  }
  const first = trimmed.indexOf('{')
  const last = trimmed.lastIndexOf('}')
  if (first >= 0 && last > first) {
    try {
      return JSON.parse(trimmed.slice(first, last + 1))
    } catch {
      /* 继续尝试 */
    }
  }
  const lines = trimmed.split(/\r?\n/).reverse()
  for (const line of lines) {
    const candidate = line.trim()
    if (!candidate.startsWith('{') || !candidate.endsWith('}')) continue
    try {
      return JSON.parse(candidate)
    } catch {
      /* 下一行 */
    }
  }
  return undefined
}

function tail(text, limit = 1200) {
  const value = (text ?? '').trim()
  if (value.length <= limit) return value
  return `…${value.slice(-limit)}`
}

/** 把 python 的 JSON 结果压成模型够用的大小。 */
function condense(data, extra = {}) {
  if (data === undefined || data === null || typeof data !== 'object') {
    return extra
  }
  const value = { ...data, ...extra }

  if (value.info !== undefined && typeof value.info === 'object' && value.info !== null) {
    const info = value.info
    const qa = info.qa ?? {}
    const failedChecks = Array.isArray(qa.checks)
      ? qa.checks
          .filter((check) => check && (check.status === 'FAIL' || check.status === 'WARN'))
          .map((check) => ({
            name: check.name,
            status: check.status,
            detail: check.detail ?? '',
            fix: check.fix ?? '',
          }))
      : []
    value.info = {
      dir: info.dir,
      opju: info.opju,
      files: info.files,
      n_curves: info.n_curves,
      plot_code: info.plot_code,
      colors_unique: info.colors_unique,
      color_source: info.color_source,
      width_mm: info.width_mm,
      height_mm: info.height_mm,
      opju_only: info.opju_only,
      qa: { ok: qa.ok, summary: qa.summary },
      qa_issues: failedChecks,
    }
    delete value.data
  }
  return value
}

function jsonValue(value) {
  try {
    return JSON.parse(JSON.stringify(value))
  } catch {
    return undefined
  }
}

// ---------------------------------------------------------------------------
// 公共：解析工作目录与路径
// ---------------------------------------------------------------------------

function workdirOf(exec) {
  const cwd = exec?.agent?.session?.header?.cwd
  if (typeof cwd === 'string' && cwd !== '') return cwd
  return process.cwd()
}

function resolvePath(workdir, value) {
  if (typeof value !== 'string' || value.trim() === '') return value
  return path.isAbsolute(value) ? value : path.resolve(workdir, value)
}

function looksLikePath(value) {
  return /[\\/]/.test(value) || /\.(spec|txt|json|ini)$/i.test(value)
}

/** spec 既可以是文件路径，也可以是内联 "k: v" 文本。 */
function resolveSpec(workdir, value) {
  if (typeof value !== 'string' || value.trim() === '') return ''
  const asPath = resolvePath(workdir, value)
  if (fs.existsSync(asPath) && fs.statSync(asPath).isFile()) return asPath
  if (looksLikePath(value)) return asPath // 交给 python 报「spec 文件不存在」
  return value
}

function formatsOf(value) {
  if (Array.isArray(value)) return value.filter((item) => typeof item === 'string').join(',')
  return typeof value === 'string' ? value : undefined
}

function pushFlag(args, flag, value) {
  if (value === undefined || value === null || value === '') return
  args.push(flag, String(value))
}

async function writeAnswers(answers) {
  if (answers === undefined || answers === null || typeof answers !== 'object' || Array.isArray(answers)) {
    return null
  }
  const file = path.join(os.tmpdir(), `dsh-origin-answers-${randomUUID()}.json`)
  await fsp.writeFile(file, JSON.stringify(answers), 'utf8')
  return file
}

// ---------------------------------------------------------------------------
// 公共：跑 origin_kit 并投影
// ---------------------------------------------------------------------------

async function runKit(subcommand, argv, { exec, config, timeoutMs, label }) {
  const python = await resolvePython(config)
  if (python.exe === null) {
    return {
      ok: false,
      exitCode: EXIT_ENV,
      stage: 'env',
      error:
        '没有找到同时装了 pywin32 与 numpy 的 Python 解释器。请安装后重试，或在插件 config 里设置 pythonPath。',
      tried: python.tried,
      command: `origin_kit.py ${subcommand}`,
    }
  }

  const workdir = workdirOf(exec)
  const args = [KIT, subcommand, ...argv, '--json']
  const result = await runProcess(python.exe, args, {
    cwd: workdir,
    timeoutMs,
    signal: exec?.signal,
    env: config?.originExe ? { ORIGIN_EXE: config.originExe } : undefined,
  })

  const data = parseJsonLoose(result.stdout)
  const command = `${label ?? subcommand}`
  const base = { command }

  if (result.aborted) {
    return { ...base, ok: false, exitCode: null, stage: 'aborted', error: '调用被取消。' }
  }
  if (result.timedOut) {
    return {
      ...base,
      ok: false,
      exitCode: null,
      stage: 'timeout',
      error: `命令超时（${Math.round((timeoutMs ?? 0) / 1000)} 秒）已被终止。冷启动 Origin 约 5–6 秒；若 Origin 正被占用，先保存并关闭它。`,
    }
  }
  if (result.error !== undefined && data === undefined) {
    return { ...base, ok: false, exitCode: null, stage: 'spawn', error: result.error }
  }

  const exitCode = result.code ?? EXIT_PLOT
  const payload = condense(data, {})

  if (exitCode === EXIT_CONFIRM || payload?.needs_confirmation === true) {
    return {
      ...base,
      ok: false,
      exitCode,
      stage: 'confirmation',
      needsConfirmation: true,
      questions: payload?.questions,
      figures: payload?.figures,
      message: '数据信息不明确：未启动 Origin、未出图。先把 questions 逐条问用户，再把答案回传。',
    }
  }

  const ok = exitCode === EXIT_OK && (payload?.ok !== false)
  const out = { ...base, ok, exitCode }
  if (payload !== undefined && payload !== null) out.data = payload
  if (payload?.stage !== undefined) out.stage = payload.stage
  if (payload?.error !== undefined) out.error = payload.error
  else if (!ok && payload === undefined) out.error = `命令以退出码 ${exitCode} 结束。`
  if (payload?.stage !== undefined && STAGE_LABEL[payload.stage] !== undefined) {
    out.stageLabel = STAGE_LABEL[payload.stage]
  }

  if (!ok) {
    const detail = tail(result.stderr)
    if (detail !== '') out.stderr = detail
  } else if (result.stderr.trim() !== '' && payload?.ok === true) {
    const warn = tail(result.stderr, 600)
    if (warn !== '') out.stderr = warn
  }
  return out
}

// ---------------------------------------------------------------------------
// 结果渲染
// ---------------------------------------------------------------------------

function qaLine(qa) {
  if (qa === undefined || qa === null || qa.summary === undefined) return null
  const s = qa.summary
  return `QA：PASS ${s.pass ?? 0} · WARN ${s.warn ?? 0} · FAIL ${s.fail ?? 0}${qa.ok ? '（通过）' : '（未通过，不要直接交付）'}`
}

function renderResult(args, value) {
  const lines = []
  const stage = value.stageLabel ?? value.stage

  if (value.needsConfirmation === true) {
    lines.push('需要确认：数据信息不明确，未启动 Origin、未出图。')
    if (Array.isArray(value.questions) && value.questions.length > 0) {
      lines.push('请逐条问用户（可用 ask_user_question），然后把 { id: 用户选择 } 作为 answers 传回：')
      for (const question of value.questions) {
        lines.push(`- id=${question.id}：${question.prompt}`)
        if (question.why) lines.push(`  原因：${question.why}`)
        const options = Array.isArray(question.options) ? question.options : []
        for (const option of options) lines.push(`  · ${option.label}`)
        if (question.default !== undefined) lines.push(`  默认值：${JSON.stringify(question.default)}`)
      }
    }
    if (Array.isArray(value.figures)) {
      lines.push('以下图需要确认：')
      for (const figure of value.figures) {
        lines.push(`- ${figure.name}：${(figure.questions ?? []).map((q) => q.id).join(', ')}`)
      }
    }
    return lines.join('\n')
  }

  const data = value.data ?? {}

  // 体检类结果即使 ok=false 也要把逐项结论摊开，否则只剩一句“未知错误”。
  // doctor 与 verify 都用 checks 承载结论，但语义不同：doctor 查环境（带 origin/python），
  // verify 查已导出的图件（带 summary/stats）。这里按载荷特征分派，别把 verify 说成体检。
  if (data.checks !== undefined) {
    const checks = Array.isArray(data.checks) ? data.checks : []
    const failed = checks.filter((check) => check.status === 'FAIL')
    const warned = checks.filter((check) => check.status === 'WARN')
    const isDoctor = data.origin !== undefined || data.python !== undefined
    const summary = data.summary ?? {}
    const counts = `PASS ${summary.pass ?? checks.length - failed.length - warned.length} · WARN ${summary.warn ?? warned.length} · FAIL ${summary.fail ?? failed.length}`

    if (isDoctor) {
      lines.push(`环境体检：${failed.length === 0 ? '通过' : `${failed.length} 项 FAIL`}${warned.length > 0 ? ` · ${warned.length} 项 WARN` : ''}`)
      for (const check of [...failed, ...warned]) {
        lines.push(`- ${check.status} ${check.name}：${check.detail ?? ''}${check.fix ? ` → ${check.fix}` : ''}`)
      }
      const origin = data.origin ?? {}
      if (origin.exe) lines.push(`Origin：${origin.exe}（来源 ${origin.source ?? '未知'}）`)
      const python = data.python ?? {}
      if (python.exe) lines.push(`Python：${python.exe}${python.version ? ` (${python.version})` : ''}`)
      if (failed.length > 0) {
        lines.push('', '先把 FAIL 项修好再出图。')
      } else {
        lines.push('（doctor 只做静态检查，COM 连接未验证。）')
      }
      return lines.join('\n')
    }

    lines.push(`图件核验：${failed.length === 0 ? '通过' : `${failed.length} 项 FAIL`}（${counts}）`)
    for (const check of checks) {
      lines.push(`- ${check.status} ${check.name}：${check.detail ?? ''}${check.fix ? ` → ${check.fix}` : ''}`)
    }
    if (failed.length > 0) lines.push('', '有 FAIL 项，这张图不要直接交付；按上面的 fix 重出。')
    return lines.join('\n')
  }

  if (value.ok !== true) {
    lines.push(`失败${stage ? `（${stage}）` : ''}：${value.error ?? '未知错误'}`)
    if (value.exitCode !== null && value.exitCode !== undefined) lines.push(`退出码：${value.exitCode}`)
    if (value.data?.failed !== undefined) lines.push(`失败项：${value.data.failed}`)
    if (value.stderr) lines.push('', value.stderr)
    return lines.join('\n')
  }

  if (data.info !== undefined && typeof data.info === 'object') {
    const info = data.info
    lines.push(`出图完成：${info.dir ?? ''}`)
    const bits = []
    if (info.n_curves !== undefined) bits.push(`曲线 ${info.n_curves} 条`)
    if (info.plot_code !== undefined) bits.push(`plot=${info.plot_code}`)
    if (info.colors_unique !== undefined && info.n_curves !== undefined) {
      const viaPixel = info.color_source === 'image' ? '（像素核验）' : ''
      bits.push(`配色唯一 ${info.colors_unique}/${info.n_curves}${viaPixel}`)
    }
    if (info.width_mm !== undefined && info.height_mm !== undefined) {
      bits.push(`${Number(info.width_mm).toFixed(1)}×${Number(info.height_mm).toFixed(1)} mm`)
    }
    if (bits.length > 0) lines.push(bits.join(' · '))
    if (info.opju) lines.push(`主产物 opju：${info.opju}`)
    const files = info.files ?? {}
    for (const key of Object.keys(files).sort()) lines.push(`${key}：${files[key]}`)
    if (info.opju_only === true) lines.push('说明：--opju-only 只输出可编辑工程，未导图片。')
    const qa = qaLine(info.qa)
    if (qa) lines.push(qa)
    const issues = Array.isArray(info.qa_issues) ? info.qa_issues : []
    for (const issue of issues) {
      lines.push(`  - ${issue.status} ${issue.name}：${issue.detail}${issue.fix ? ` → ${issue.fix}` : ''}`)
    }
    if (data.data?.qa_path) lines.push(`QA 报告：${data.data.qa_path}`)
    return lines.join('\n')
  }

  if (data.plan !== undefined && typeof data.plan === 'object') {
    const plan = data.plan
    lines.push('出图计划（dry-run，未启动 Origin）')
    lines.push(
      [
        plan.data !== undefined ? `数据 ${plan.data}` : null,
        plan.rows !== undefined ? `${plan.rows} 行` : null,
        plan.n_series !== undefined ? `${plan.n_series} 个系列` : null,
        plan.plot_key !== undefined ? `${plan.plot_key}(${plan.plot_code})` : null,
        plan.journal !== undefined ? `期刊 ${plan.journal}` : null,
        plan.column !== undefined ? `栏宽 ${plan.column}` : null,
        plan.width_mm !== undefined ? `${Number(plan.width_mm).toFixed(1)}×${Number(plan.height_mm).toFixed(1)} mm` : null,
        plan.dpi_raster !== undefined ? `png ${plan.dpi_raster}dpi / tif ${plan.dpi_line}dpi` : null,
        Array.isArray(plan.formats) ? `格式 ${plan.formats.join(',')}` : null,
      ]
        .filter(Boolean)
        .join(' · '),
    )
    for (const warning of Array.isArray(plan.warnings) ? plan.warnings : []) lines.push(`warn：${warning}`)
    return lines.join('\n')
  }

  // 批量结果：origin_kit 把统计摊在顶层（total/success/failed/skipped），
  // 也兼容嵌套在 summary 里的写法。skipped 可能是数组（图名）或数字。
  if (data.results !== undefined && (data.total !== undefined || data.summary !== undefined)) {
    const summary = data.summary ?? data
    const skipped = data.skipped
    const skippedCount = Array.isArray(skipped) ? skipped.length : (skipped ?? 0)
    lines.push(
      `批量出图：成功 ${summary.success ?? 0} / 失败 ${summary.failed ?? 0} / 跳过 ${skippedCount}（共 ${summary.total ?? 0}）`,
    )
    for (const result of data.results ?? []) {
      const qa = result.qa ? ` QA ${result.qa.pass ?? 0}/${result.qa.warn ?? 0}/${result.qa.fail ?? 0}` : ''
      lines.push(`- ${result.name}：${result.ok ? '成功' : '失败'}${result.dir ? ` → ${result.dir}` : ''}${qa}`)
    }
    if (Array.isArray(skipped) && skipped.length > 0) lines.push(`跳过：${skipped.join('、')}`)
    if ((summary.failed ?? 0) > 0) lines.push('', '有失败项，先看上面的 QA 计数再决定是否交付。')
    return lines.join('\n')
  }

  if (data.recommended !== undefined) {
    lines.push(`推荐解释器：${data.recommended ?? '无'}`)
    for (const candidate of Array.isArray(data.candidates) ? data.candidates : []) {
      lines.push(`- ${candidate.ok ? '[*]' : '[ ]'} ${candidate.exe} ${candidate.version ?? ''} 缺:${(candidate.missing ?? []).join('、') || '-'}`)
    }
    return lines.join('\n')
  }

  if (data.files !== undefined && data.next !== undefined) {
    lines.push('已生成模板：')
    for (const file of data.files ?? []) lines.push(`- ${file}`)
    lines.push('', `下一步：${data.next}`)
    return lines.join('\n')
  }

  if (data.ok !== undefined && Object.keys(data).length <= 2) {
    lines.push(value.ok ? '完成。' : '失败。')
    return lines.join('\n')
  }

  lines.push(JSON.stringify(data, null, 2).slice(0, 4000))
  return lines.join('\n')
}

// ---------------------------------------------------------------------------
// JSON Schema 片段（DSH 只支持 type/properties/required/additionalProperties/items/enum/const/description）
// ---------------------------------------------------------------------------

const outputSchema = {
  type: 'object',
  properties: {
    ok: { type: 'boolean', description: '是否成功' },
    exitCode: { type: 'integer', description: 'origin_kit.py 退出码；被取消或超时时省略' },
    stage: { type: 'string', description: '失败阶段：prepare/session/env/figure/confirmation/timeout' },
    stageLabel: { type: 'string' },
    error: { type: 'string' },
    message: { type: 'string' },
    needsConfirmation: { type: 'boolean' },
    questions: { type: 'array', items: { type: 'object' } },
    figures: { type: 'array', items: { type: 'object' } },
    data: { type: 'object' },
    stderr: { type: 'string' },
    command: { type: 'string' },
    tried: { type: 'array', items: { type: 'object' } },
  },
  required: ['ok'],
  additionalProperties: false,
}

const output = {
  schema: outputSchema,
  render: (args, value) => [{ type: 'text', text: renderResult(args, value) }],
}

function toolResult(payload) {
  const cleaned = {}
  for (const [key, value] of Object.entries(payload)) {
    // 输出 schema 里没有可空字段：null 与 undefined 一律省略，避免校验失败。
    if (value === undefined || value === null) continue
    const json = jsonValue(value)
    if (json === undefined || json === null) continue
    cleaned[key] = json
  }
  return cleaned
}

// ---------------------------------------------------------------------------
// 参数 schema
// ---------------------------------------------------------------------------

const plotParameters = {
  type: 'object',
  properties: {
    data: {
      type: 'string',
      description: '数据文件路径（.csv/.xlsx/.xls）。相对路径按会话工作目录解析。必填。',
    },
    spec: {
      type: 'string',
      description:
        'spec：spec 文件路径，或内联文本（如 "x: Concentration (nM)\\ny: Fluorescence (a.u.)\\nplot: line_symbol"）。',
    },
    overrides: {
      type: 'object',
      description:
        '覆盖 spec 键值，如 {"plot":"scatter","journal":"acs","column":"double"}。等价于 --set key=value。',
    },
    out: { type: 'string', description: '输出根目录，默认 out。' },
    project: { type: 'string', description: '项目子目录名，默认 paper1；允许中文。' },
    name: {
      type: 'string',
      description: '图 id，必须匹配 ^[A-Za-z][A-Za-z0-9_-]{0,39}$，如 Fig1、Fig2b、FigS3。默认 Fig1。',
    },
    journal: { type: 'string', enum: ['nature', 'acs', 'rsc'], description: '期刊预设，默认 nature。' },
    column: { type: 'string', description: 'single / 1.5 / double，默认 single。' },
    width: { type: 'number', description: '页面宽度（mm），覆盖预设。' },
    height: { type: 'number', description: '页面高度（mm），覆盖预设。' },
    formats: {
      type: 'array',
      items: { type: 'string' },
      description: '导出格式，默认 png,tif,pdf,eps。可选 png/tif/pdf/eps/opju。',
    },
    opjuOnly: { type: 'boolean', description: '只输出可编辑 .opju 工程，不导图片。' },
    dpi: { type: 'integer', description: '覆盖 TIFF/线条 dpi。' },
    legendPos: {
      type: 'string',
      enum: ['outside-top', 'top-right', 'top-left', 'bottom-right', 'bottom-left'],
      description: '图例位置。',
    },
    sheet: { type: 'string', description: 'Excel 工作表名；多表时必须指定。' },
    show: { type: 'boolean', description: '显示 Origin 窗口（默认后台）。' },
    close: { type: 'boolean', description: '出图后关闭本任务启动的 Origin。' },
    reuse: {
      type: 'boolean',
      description: '强制复用用户正在使用的 Origin 实例（会新建工程，可能丢弃未保存内容）。默认只在附加到有可见窗口的活动实例时拒绝；后台残留实例会被安全接管。',
    },
    keepProject: { type: 'boolean', description: '在已有工程里追加，而不是新建工程。' },
    allowFormula: { type: 'boolean', description: '允许含公式列的数据（默认拒绝，建议先在 Excel 里粘贴为值）。' },
    answers: {
      type: 'object',
      description: '确认问题的答案：{ question_id: 用户选择的 value }。',
    },
  },
  required: ['data'],
  additionalProperties: false,
}

// ---------------------------------------------------------------------------
// 命令拼装
// ---------------------------------------------------------------------------

function plotArgv(args, { dryRun }) {
  const workdir = args.__workdir
  const argv = ['--data', resolvePath(workdir, args.data)]
  const spec = resolveSpec(workdir, args.spec)
  if (spec !== '') argv.push('--spec', spec)
  for (const [key, value] of Object.entries(args.overrides ?? {})) {
    if (value === undefined || value === null) continue
    argv.push('--set', `${key}=${value}`)
  }
  if (args.out !== undefined) argv.push('--out', resolvePath(workdir, args.out))
  pushFlag(argv, '--project', args.project)
  pushFlag(argv, '--name', args.name)
  pushFlag(argv, '--journal', args.journal)
  pushFlag(argv, '--column', args.column)
  pushFlag(argv, '--width', args.width)
  pushFlag(argv, '--height', args.height)
  pushFlag(argv, '--formats', formatsOf(args.formats))
  pushFlag(argv, '--dpi', args.dpi)
  pushFlag(argv, '--legend-pos', args.legendPos)
  pushFlag(argv, '--sheet', args.sheet)
  if (args.opjuOnly === true) argv.push('--opju-only')
  if (dryRun) argv.push('--dry-run')
  if (args.show === true) argv.push('--show')
  if (args.close === true) argv.push('--close')
  if (args.reuse === true) argv.push('--reuse')
  if (args.keepProject === true) argv.push('--keep-project')
  if (args.allowFormula === true) argv.push('--allow-formula')
  return argv
}

async function withAnswers(argv, answers) {
  const file = await writeAnswers(answers)
  if (file === null) return { argv, cleanup: async () => {} }
  return {
    argv: [...argv, '--answers', file],
    cleanup: async () => {
      await fsp.rm(file, { force: true }).catch(() => {})
    },
  }
}

function withWorkdir(args, exec) {
  return { ...args, __workdir: workdirOf(exec) }
}

// ---------------------------------------------------------------------------
// 工具定义
// ---------------------------------------------------------------------------

const TOOLS = [
  {
    name: 'origin_doctor',
    description:
      '静态体检本机 Origin 作图环境（不启动 Origin）：找 Origin 安装路径与版本、找装了 pywin32+numpy 的 Python、检查依赖。' +
      '第一次用 Origin 出图前先跑这个；[FAIL] 先修，[WARN] origin_process 表示 Origin 正在运行（默认会拒绝复用）。',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    timeoutMs: TIMEOUT_LIGHT_MS,
    execute: async (args, exec) => toolResult(await runKit('doctor', [], { exec, config: exec.config, timeoutMs: TIMEOUT_LIGHT_MS })),
  },
  {
    name: 'origin_env',
    description:
      '探测本机所有 Python 解释器，报告哪些装了 pywin32 + numpy，并给出推荐解释器的绝对路径。' +
      '用于排查「命令能跑但 import 失败」的多 Python 机器问题。',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    timeoutMs: TIMEOUT_LIGHT_MS,
    execute: async (args, exec) => toolResult(await runKit('env', [], { exec, config: exec.config, timeoutMs: TIMEOUT_LIGHT_MS })),
  },
  {
    name: 'origin_init',
    description:
      '生成 Origin 出图脚手架到指定目录：<name>.spec 规格模板、demo.csv 示例数据、batch.json 批量清单，并返回可直接跑的下一条命令。',
    parameters: {
      type: 'object',
      properties: {
        dir: { type: 'string', description: '目标目录，默认 origin-work。' },
        name: { type: 'string', description: '图 id，默认 Fig1。' },
        force: { type: 'boolean', description: '覆盖已存在的文件。' },
      },
      additionalProperties: false,
    },
    timeoutMs: 60_000,
    execute: async (args, exec) => {
      const workdir = workdirOf(exec)
      const argv = ['--dir', resolvePath(workdir, args.dir ?? 'origin-work')]
      pushFlag(argv, '--name', args.name)
      if (args.force === true) argv.push('--force')
      return toolResult(await runKit('init', argv, { exec, config: exec.config, timeoutMs: 60_000 }))
    },
  },
  {
    name: 'origin_plan',
    description:
      '出图预检（dry-run）：解析数据、spec、期刊预设、尺寸、dpi、格式并做数据体检，返回执行计划；不启动 Origin、不写图。' +
      '数据有歧义时返回 needsConfirmation 与 questions（此时绝不要出图，先问用户）。参数与 origin_render 相同。',
    parameters: plotParameters,
    timeoutMs: TIMEOUT_LIGHT_MS,
    execute: async (args, exec) => {
      const workdir = workdirOf(exec)
      const argv = plotArgv({ ...args, __workdir: workdir }, { dryRun: true })
      const { argv: withFile, cleanup } = await withAnswers(argv, args.answers)
      try {
        return toolResult(await runKit('plot', withFile, { exec, config: exec.config, timeoutMs: TIMEOUT_LIGHT_MS, label: 'origin_plan' }))
      } finally {
        await cleanup()
      }
    },
  },
  {
    name: 'origin_render',
    description:
      '真出图：通过 COM 驱动本机 Origin，把数据画成期刊规范图件（PNG/TIFF/PDF/EPS）并保存可继续精修的 .opju 工程，' +
      '随后自动跑读回式质量门禁（页面尺寸、字号、字体、图例、曲线数、像素/物理尺寸、非空白等）。' +
      '会新建 Origin 工程；默认拒绝复用已打开的 Origin 以免丢未保存工程。' +
      '数据/轴/列/图型不明确时返回 needsConfirmation + questions（退出码 5）：先问用户，再用 answers 回传，不要猜。' +
      '默认拒绝含公式列的 Excel（allowFormula 可放行）。',
    parameters: plotParameters,
    guidance: PROJECT_TRACEABILITY_GUIDANCE,
    timeoutMs: TIMEOUT_PLOT_MS,
    execute: async (args, exec) => {
      const workdir = workdirOf(exec)
      const argv = plotArgv({ ...args, __workdir: workdir }, { dryRun: false })
      const { argv: withFile, cleanup } = await withAnswers(argv, args.answers)
      try {
        return toolResult(await runKit('plot', withFile, { exec, config: exec.config, timeoutMs: TIMEOUT_PLOT_MS, label: 'origin_render' }))
      } finally {
        await cleanup()
      }
    },
  },
  {
    name: 'origin_batch',
    description:
      '批量出图：按 manifest.json 串行出多张图，共用同一个 Origin 会话（冷启动只付一次）。' +
      '启动 Origin 前逐项预检；有歧义返回 needsConfirmation + figures；单项失败默认停止，continueOnError 可继续。',
    parameters: {
      type: 'object',
      properties: {
        manifest: { type: 'string', description: 'manifest.json 路径（相对路径按会话工作目录解析）。必填。' },
        out: { type: 'string', description: '输出根目录，默认取 manifest 里的 out。' },
        project: { type: 'string', description: '项目子目录名，默认取 manifest。' },
        formats: { type: 'array', items: { type: 'string' }, description: '导出格式。' },
        opjuOnly: { type: 'boolean' },
        legendPos: {
          type: 'string',
          enum: ['outside-top', 'top-right', 'top-left', 'bottom-right', 'bottom-left'],
        },
        continueOnError: { type: 'boolean', description: '单项失败后继续。' },
        show: { type: 'boolean' },
        close: { type: 'boolean' },
        reuse: { type: 'boolean' },
        allowFormula: { type: 'boolean' },
        acceptDefaults: { type: 'boolean', description: '仅在用户明确说“用默认值”时才允许。' },
      },
      required: ['manifest'],
      additionalProperties: false,
    },
    guidance: PROJECT_TRACEABILITY_GUIDANCE,
    timeoutMs: 3_600_000,
    execute: async (args, exec) => {
      const workdir = workdirOf(exec)
      const argv = ['--manifest', resolvePath(workdir, args.manifest)]
      if (args.out !== undefined) argv.push('--out', resolvePath(workdir, args.out))
      pushFlag(argv, '--project', args.project)
      pushFlag(argv, '--formats', formatsOf(args.formats))
      pushFlag(argv, '--legend-pos', args.legendPos)
      if (args.opjuOnly === true) argv.push('--opju-only')
      if (args.continueOnError === true) argv.push('--continue-on-error')
      if (args.show === true) argv.push('--show')
      if (args.close === true) argv.push('--close')
      if (args.reuse === true) argv.push('--reuse')
      if (args.allowFormula === true) argv.push('--allow-formula')
      if (args.acceptDefaults === true) argv.push('--accept-defaults')
      return toolResult(await runKit('batch', argv, { exec, config: exec.config, timeoutMs: 3_600_000 }))
    },
  },
  {
    name: 'origin_verify',
    description:
      '只核验已有 PNG/TIFF 是否满足期刊要求（尺寸、dpi、RGB、非空白），不需要 Origin。' +
      'png 与 tif 至少给一个；widthMm/heightMm 给出期望物理尺寸以核对。',
    parameters: {
      type: 'object',
      properties: {
        png: { type: 'string', description: 'PNG 路径。' },
        tif: { type: 'string', description: 'TIFF 路径。' },
        widthMm: { type: 'number', description: '期望宽度（mm）。' },
        heightMm: { type: 'number', description: '期望高度（mm）。' },
        dpi: { type: 'integer', description: '期望 PNG dpi，默认 300。' },
        tifDpi: { type: 'integer', description: '期望 TIFF dpi，默认 600。' },
      },
      additionalProperties: false,
    },
    timeoutMs: TIMEOUT_LIGHT_MS,
    execute: async (args, exec) => {
      const workdir = workdirOf(exec)
      const argv = []
      if (args.png !== undefined) argv.push('--png', resolvePath(workdir, args.png))
      if (args.tif !== undefined) argv.push('--tif', resolvePath(workdir, args.tif))
      pushFlag(argv, '--width-mm', args.widthMm)
      pushFlag(argv, '--height-mm', args.heightMm)
      pushFlag(argv, '--dpi', args.dpi)
      pushFlag(argv, '--tif-dpi', args.tifDpi)
      return toolResult(await runKit('verify', argv, { exec, config: exec.config, timeoutMs: TIMEOUT_LIGHT_MS }))
    },
  },
]

// ---------------------------------------------------------------------------
// 插件入口
// ---------------------------------------------------------------------------

export function apply(ctx, config = {}) {
  const tools = ctx.tools ?? ctx.get?.('tools')
  const disposers = []

  if (tools !== undefined && tools !== null && typeof tools.register === 'function') {
    for (const definition of TOOLS) {
      const run = definition.execute
      const registered = {
        name: definition.name,
        description: definition.description,
        parameters: definition.parameters,
        output,
        timeoutMs: definition.timeoutMs,
        ...(definition.guidance === undefined ? {} : { guidance: definition.guidance }),
        execute: (args, exec) => run(args, { ...exec, config }),
      }
      if (typeof ctx.effect === 'function') {
        ctx.effect(() => tools.register(registered), `origin-automation: ${definition.name}`)
      } else {
        disposers.push(tools.register(registered))
      }
    }
  } else {
    log(ctx, 'warn', 'tools 服务不可用，Origin 工具未注册。')
  }

  // bundled skill：把 SKILL.md 与 scripts/ references/ 一起交给 skills 服务
  const skills = ctx.skills ?? ctx.get?.('skills')
  if (skills !== undefined && skills !== null && typeof skills.register === 'function') {
    try {
      const content = readSkillContent()
      const skill = {
        name: 'origin-automation',
        description:
          '在 Windows 上通过 COM 驱动本机 Origin/OriginPro，把 Excel/CSV 数据变成符合 Nature、ACS、RSC 规范的图件（TIFF/PDF/EPS/PNG）' +
          '与可继续精修的 .opju 工程。内置期刊预设、缺失值对齐、数据体检、读回式交付门禁、批量出图。' +
          '触发词：Origin 绘图、OriginPro 自动化、按这份数据画图、期刊图件、Nature 风格、批量出图、生成 opju、科研绘图自动化。',
        content,
        source: 'bundled',
        resourceBase: { kind: 'directory', path: SKILL_DIR },
      }
      if (typeof ctx.effect === 'function') {
        ctx.effect(() => skills.register(skill), 'origin-automation: skill')
      } else {
        disposers.push(skills.register(skill))
      }
    } catch (error) {
      log(ctx, 'warn', `skill 注册失败：${errorMessage(error)}`)
    }
  }

  return () => {
    for (const dispose of disposers.splice(0)) {
      try {
        dispose?.()
      } catch {
        /* 忽略清理错误 */
      }
    }
  }
}

function readSkillContent() {
  const file = path.join(SKILL_DIR, 'SKILL.md')
  const text = fs.readFileSync(file, 'utf8')
  const match = /^---\r?\n[\s\S]*?\r?\n---\r?\n/.exec(text)
  return match ? text.slice(match[0].length).trimStart() : text
}

function log(ctx, level, message) {
  try {
    const factory = ctx.logger
    const logger = typeof factory === 'function' ? factory.call(ctx, 'origin-automation') : undefined
    const method = logger?.[level]
    if (typeof method === 'function') {
      method(message)
      return
    }
  } catch {
    /* 退化到控制台 */
  }
  if (level === 'warn') console.warn(`[origin-automation] ${message}`)
  else console.log(`[origin-automation] ${message}`)
}
