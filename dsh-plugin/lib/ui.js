/**
 * Host-side HTTP bridge for the compact Klein Blue drawer inside DSH.
 * Registers POST /atelier-bleu/api and GET /atelier-bleu/media on ctx.webServer
 * with strict same-origin / local host CSRF validation.
 */
import { getBridge } from './bridge.js'

export const name = 'dsh-atelier-bleu-ui'
export const inject = ['webServer']

function sendJson(res, status, payload) {
  const body = JSON.stringify(payload)
  res.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'cache-control': 'no-store',
  })
  res.end(body)
}

function readBody(req, maxBytes = 1024 * 1024) {
  return new Promise((resolve, reject) => {
    const chunks = []
    let total = 0
    req.on('data', (chunk) => {
      total += chunk.length
      if (total > maxBytes) {
        reject(new Error('payload too large'))
        req.destroy()
        return
      }
      chunks.push(chunk)
    })
    req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')))
    req.on('error', reject)
  })
}

export function isOriginAllowed(headers = {}) {
  const host = typeof headers.host === 'string' ? headers.host : ''
  const hostLocal = /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/i.test(host)
  const site = String(headers['sec-fetch-site'] || '').toLowerCase()
  const origin = headers.origin
  if (site === 'cross-site' || site === 'same-site') return false
  if (origin === undefined || origin === '') return true
  if (origin === 'null') return hostLocal && (site === '' || site === 'none')
  if (/^app:/i.test(String(origin))) return hostLocal
  try {
    return new URL(origin).host === host
  } catch {
    return false
  }
}

export async function dispatchUiOp(bridge, reqBody) {
  const op = String((reqBody && reqBody.op) || '')
  switch (op) {
    case 'bootstrap': {
      const health = await bridge.health(1200)
      if (!health.ok) {
        await bridge.ensureRunning()
      }
      const [state, overview, balance, memory, accounts, personas, outputs, jobs] = await Promise.all([
        bridge.api('/state').catch(() => ({ paused: false })),
        bridge.api('/atelier/overview').catch(() => ({})),
        bridge.api('/atelier/runninghub-balance').catch(() => ({ balance: null })),
        bridge.api('/atelier/memory/summary', { query: { limit: 15 } }).catch(() => ({ total_records: 0, by_account: {}, recent: [] })),
        bridge.api('/accounts').catch(() => []),
        bridge.api('/personas').catch(() => []),
        bridge.api('/atelier/outputs/recent', { query: { limit: 12 } }).catch(() => ({ items: [] })),
        bridge.api('/atelier/pipelines/jobs').catch(() => ({ items: [] })),
      ])
      return {
        ok: true,
        online: true,
        paused: Boolean(state && state.paused),
        overview,
        balance: balance ? balance.balance : null,
        memory,
        accounts,
        personas,
        outputs: (outputs && outputs.items) || [],
        jobs: (jobs && jobs.items) || [],
      }
    }
    case 'pause':
      return { ok: true, data: await bridge.api('/automation/pause', { method: 'POST', body: { paused: Boolean(reqBody.paused) } }) }
    case 'accountCreate':
      return { ok: true, data: await bridge.api('/accounts', { method: 'POST', body: { name: reqBody.name, platform: reqBody.platform || 'douyin' } }) }
    case 'accountLogin':
      return { ok: true, data: await bridge.api(`/accounts/${reqBody.account_id}/login`, { method: 'POST', body: {} }) }
    case 'accountStatus':
      return { ok: true, data: await bridge.api(`/accounts/${reqBody.account_id}/status`) }
    case 'accountBindPersona':
      return { ok: true, data: await bridge.api(`/accounts/${reqBody.account_id}/persona`, { method: 'PUT', body: { persona_id: reqBody.persona_id || null } }) }
    case 'commentsSync':
      return { ok: true, data: await bridge.api('/comments/sync', { method: 'POST', body: { account_id: reqBody.account_id, platform: reqBody.platform || 'douyin', limit: 30, draft_pending: false } }) }
    case 'memoryBackfill':
      return { ok: true, data: await bridge.api('/atelier/memory/backfill', { method: 'POST', body: {} }) }
    case 'libraryBrowse':
      return {
        ok: true,
        data: await bridge.api('/atelier/library/browse', {
          query: { kind: reqBody.kind || 'anime', folder: reqBody.folder || '', limit: reqBody.limit || 60 },
        }),
      }
    case 'registerOutput':
      return { ok: true, data: await bridge.api('/atelier/outputs/register-asset', { method: 'POST', query: { path: reqBody.path } }) }
    case 'stopJob':
      return { ok: true, data: await bridge.api(`/atelier/pipelines/jobs/${reqBody.job_id}/stop`, { method: 'POST', body: {} }) }
    case 'xStatus':
      return { ok: true, data: await bridge.api('/atelier/x/status') }
    case 'xLogin':
      return { ok: true, data: await bridge.api('/atelier/x/login', { method: 'POST', body: {} }) }
    default:
      throw new Error(`不支持的 UI 操作: ${op}`)
  }
}

export function apply(ctx, config = {}) {
  const bridge = getBridge(config)

  ctx.effect(() => ctx.webServer.register({
    kind: 'exact',
    path: '/atelier-bleu/api',
    handler: async (req, res) => {
      if (req.method !== 'POST') return sendJson(res, 405, { ok: false, error: 'POST only' })
      if (!isOriginAllowed(req.headers)) return sendJson(res, 403, { ok: false, error: 'cross-origin request rejected' })
      const ctype = String(req.headers['content-type'] || '').toLowerCase()
      if (!ctype.includes('application/json')) return sendJson(res, 415, { ok: false, error: 'content-type must be application/json' })
      try {
        const raw = await readBody(req)
        const payload = raw.trim() ? JSON.parse(raw) : {}
        const result = await dispatchUiOp(bridge, payload)
        sendJson(res, 200, result)
      } catch (err) {
        sendJson(res, 400, { ok: false, error: err && err.message ? err.message : String(err) })
      }
    },
  }))

  ctx.effect(() => ctx.webServer.register({
    kind: 'exact',
    path: '/atelier-bleu/media',
    handler: async (req, res) => {
      if (req.method !== 'GET') return sendJson(res, 405, { ok: false, error: 'GET only' })
      try {
        const parsed = new URL(req.url, 'http://127.0.0.1')
        const rel = parsed.searchParams.get('path') || ''
        const scope = parsed.searchParams.get('scope') || 'outputs'
        if (!rel) return sendJson(res, 400, { ok: false, error: 'missing path' })
        await bridge.ensureRunning()
        const endpoint = scope === 'library' ? '/api/v1/atelier/library/file' : '/api/v1/atelier/outputs/file'
        const upstream = await fetch(`${bridge.baseUrl}${endpoint}?path=${encodeURIComponent(rel)}`, {
          headers: req.headers.range ? { range: req.headers.range } : undefined,
        })
        const headers = { 'cache-control': 'no-store' }
        for (const k of ['content-type', 'content-length', 'content-range', 'accept-ranges']) {
          const v = upstream.headers.get(k)
          if (v) headers[k] = v
        }
        res.writeHead(upstream.status, headers)
        const buf = Buffer.from(await upstream.arrayBuffer())
        res.end(buf)
      } catch (err) {
        sendJson(res, 502, { ok: false, error: err && err.message ? err.message : String(err) })
      }
    },
  }))
}
