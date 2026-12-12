/**
 * Subprocess runner for python/cli.py with cooperative AbortSignal cancellation
 * and long CPU timeout support (zero background daemon required).
 */
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const PKG_ROOT = fileURLToPath(new URL('..', import.meta.url))
const CLI_SCRIPT = join(PKG_ROOT, 'python', 'cli.py')

export function resolvePythonExe(config = {}) {
  const candidates = [
    config.pythonExe,
    process.env.VREV_PYTHON_EXE,
    'd:\\末流\\.venv\\Scripts\\python.exe',
    'python',
  ].filter(Boolean)
  for (const c of candidates) {
    if (c === 'python' || existsSync(c)) return c
  }
  return 'python'
}

export function runPythonCli(subcommand, cliArgs = [], { config = {}, stdinJson = null, timeoutMs = 660_000, signal } = {}) {
  return new Promise((resolve, reject) => {
    const pythonExe = resolvePythonExe(config)
    const args = ['-X', 'utf8', CLI_SCRIPT, subcommand, ...cliArgs]
    const child = spawn(pythonExe, args, {
      cwd: PKG_ROOT,
      windowsHide: true,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
      stdio: ['pipe', 'pipe', 'pipe'],
    })

    let stdout = ''
    let stderr = ''
    let settled = false

    const finish = (fn, val) => {
      if (settled) return
      settled = true
      if (timer) clearTimeout(timer)
      if (signal && onAbort) signal.removeEventListener('abort', onAbort)
      fn(val)
    }

    const killChild = () => {
      try { child.kill('SIGTERM') } catch { /* ignore */ }
    }

    const timer = timeoutMs > 0
      ? setTimeout(() => {
          killChild()
          finish(reject, new Error(`Python 引擎超时 (${Math.round(timeoutMs / 1000)}s)`))
        }, timeoutMs)
      : null

    const onAbort = () => {
      killChild()
      finish(reject, new Error('任务已被用户取消'))
    }
    if (signal) {
      if (signal.aborted) {
        killChild()
        finish(reject, new Error('任务已被用户取消'))
        return
      }
      signal.addEventListener('abort', onAbort, { once: true })
    }

    child.stdout.setEncoding('utf8')
    child.stderr.setEncoding('utf8')
    child.stdout.on('data', (chunk) => { stdout += chunk })
    child.stderr.on('data', (chunk) => { stderr += chunk })

    child.on('error', (err) => finish(reject, err))
    child.on('close', (code) => {
      const trimmed = stdout.trim()
      let parsed = null
      if (trimmed) {
        try { parsed = JSON.parse(trimmed) } catch { /* handled below */ }
      }
      if (parsed && typeof parsed === 'object') {
        if (parsed.ok === false) {
          finish(reject, new Error(parsed.error || `Python 引擎返回错误 (code=${code})`))
        } else {
          finish(resolve, parsed)
        }
        return
      }
      if (code !== 0) {
        finish(reject, new Error(`Python 引擎退出异常 (code=${code}): ${stderr.trim() || trimmed || 'no output'}`))
        return
      }
      finish(reject, new Error(`Python 引擎输出非合法 JSON: ${trimmed.slice(0, 300)}`))
    })

    if (stdinJson !== null && stdinJson !== undefined) {
      child.stdin.write(JSON.stringify(stdinJson), 'utf8')
    }
    child.stdin.end()
  })
}
