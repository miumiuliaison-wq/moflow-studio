/**
 * Local HTTP & process lifecycle bridge to d:\末流\service.py (127.0.0.1:7861).
 * Zero rewrites: reuses all verified Python services (MemoryStore, WorkflowRunner,
 * CreatorBrowser, Comments, Schedule, PromptCompiler, RealismGate).
 */
import crypto from 'node:crypto'
import { existsSync } from 'node:fs'
import { execFile, spawn } from 'node:child_process'
import { join } from 'node:path'
import { promisify } from 'node:util'

const DEFAULT_ROOT = process.env.ATELIER_REPO_ROOT || 'd:\\末流'
const DEFAULT_PORT = Number(process.env.ATELIER_PORT || 7861)
const execFileAsync = promisify(execFile)

class AtelierBridge {
  constructor({ repoRoot = DEFAULT_ROOT, port = DEFAULT_PORT } = {}) {
    this.repoRoot = repoRoot
    this.port = port
    this.baseUrl = `http://127.0.0.1:${port}`
    this.controlToken = process.env.MOFLOW_CONTROL_TOKEN || crypto.randomBytes(24).toString('hex')
    this.sessionCookie = ''
    this.bootPromise = null
  }

  async health(timeoutMs = 1500) {
    try {
      const res = await fetch(`${this.baseUrl}/api/v1/health`, {
        signal: AbortSignal.timeout(timeoutMs),
      })
      if (!res.ok) return { ok: false, status: res.status }
      const data = await res.json().catch(() => ({}))
      return { ok: true, data }
    } catch {
      return { ok: false }
    }
  }

  async ensureRunning() {
    const first = await this.health(1200)
    if (first.ok) return true
    if (this.bootPromise) return this.bootPromise

    this.bootPromise = (async () => {
      const pyw = join(this.repoRoot, '.venv', 'Scripts', 'pythonw.exe')
      const py = join(this.repoRoot, '.venv', 'Scripts', 'python.exe')
      const exe = existsSync(pyw) ? pyw : py
      const service = join(this.repoRoot, 'service.py')
      if (!existsSync(exe) || !existsSync(service)) {
        throw new Error(`Atelier Bleu 后端未找到：${service}`)
      }
      const child = spawn(exe, [service, '--port', String(this.port)], {
        cwd: this.repoRoot,
        detached: true,
        stdio: 'ignore',
        windowsHide: true,
        env: { ...process.env, MOFLOW_CONTROL_TOKEN: this.controlToken },
      })
      child.unref()

      for (let i = 0; i < 50; i += 1) {
        await new Promise((r) => setTimeout(r, 400))
        const h = await this.health(1200)
        if (h.ok) return true
      }
      throw new Error(`Atelier Bleu 本地服务 (${this.port}) 启动超时`)
    })().finally(() => {
      this.bootPromise = null
    })

    return this.bootPromise
  }

  async ensureCookie() {
    if (this.sessionCookie) return this.sessionCookie
    const res = await fetch(`${this.baseUrl}/`, { signal: AbortSignal.timeout(5000) })
    const raw = res.headers.get('set-cookie') || ''
    const match = raw.match(/moflow_session=([^;\s]+)/)
    if (match) this.sessionCookie = `moflow_session=${match[1]}`
    return this.sessionCookie
  }

  async searchVideoPrompts({ query = '', model, limit = 2 }) {
    const executable = join(this.repoRoot, '.venv', 'Scripts', 'python.exe')
    const { stdout } = await execFileAsync(executable, [
      '-X', 'utf8', '-m', 'backend.prompt_library', `--model=${model}`,
      `--query=${query}`, `--limit=${limit}`,
    ], { cwd: this.repoRoot, windowsHide: true, timeout: 5000 })
    return JSON.parse(stdout)
  }

  async runPromptTool(operation, payload) {
    const executable = join(this.repoRoot, '.venv', 'Scripts', 'python.exe')
    return new Promise((resolve, reject) => {
      const child = spawn(executable, ['-X', 'utf8', '-m', 'backend.prompt_library', `--operation=${operation}`], {
        cwd: this.repoRoot, windowsHide: true, signal: AbortSignal.timeout(15_000),
      })
      let stdout = ''
      let stderr = ''
      child.stdout.setEncoding('utf8').on('data', data => { stdout += data })
      child.stderr.setEncoding('utf8').on('data', data => { stderr += data })
      child.on('error', reject)
      child.stdin.on('error', reject)
      child.on('close', code => {
        if (code !== 0) return reject(new Error(stderr.trim() || `Prompt tool exited (${code})`))
        try { resolve(JSON.parse(stdout)) } catch (error) { reject(error) }
      })
      child.stdin.end(JSON.stringify(payload), 'utf8')
    })
  }

  async api(path, { method = 'GET', body, query, timeoutMs = 45000 } = {}) {
    await this.ensureRunning()
    let url = `${this.baseUrl}/api/v1${path}`
    if (query && typeof query === 'object') {
      const sp = new URLSearchParams()
      for (const [k, v] of Object.entries(query)) {
        if (v !== undefined && v !== null && v !== '') sp.set(k, String(v))
      }
      const qs = sp.toString()
      if (qs) url += `?${qs}`
    }

    const write = !['GET', 'HEAD', 'OPTIONS'].includes(method.toUpperCase())
    const send = async () => {
      const headers = {}
      if (body !== undefined) headers['content-type'] = 'application/json'
      if (write) {
        headers['x-moflow-control'] = this.controlToken
        const cookie = await this.ensureCookie()
        if (cookie) headers.cookie = cookie
      }
      return fetch(url, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(timeoutMs),
      })
    }

    let res = await send()
    if (write && res.status === 401) {
      this.sessionCookie = ''
      await this.ensureCookie()
      res = await send()
    }
    const text = await res.text()
    let data = null
    try { data = text ? JSON.parse(text) : null } catch { data = { raw: text } }
    if (!res.ok) {
      const msg = (data && (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))) || `HTTP ${res.status}`
      throw new Error(msg)
    }
    return data
  }
}

let singleton = null
export function getBridge(config = {}) {
  if (!singleton) singleton = new AtelierBridge(config)
  return singleton
}

export { AtelierBridge }
