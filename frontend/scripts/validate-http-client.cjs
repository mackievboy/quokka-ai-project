const assert = require('node:assert/strict')
const http = require('node:http')

const { ApiClientError, requestJson } = require('../src/api/client.ts')
const { fetchPublicStorePage } = require('../src/api/publicRead.ts')
const { createPublicReadPreviewModeRequester } = require('../src/features/publicReadPreview/dataSource.ts')

const nativeSetTimeout = global.setTimeout

function delayedResponse(response, status, body, delayMs) {
  response.writeHead(status, { 'Content-Type': 'application/json' })
  response.flushHeaders()
  const timer = nativeSetTimeout(() => response.end(body), delayMs)
  response.once('close', () => clearTimeout(timer))
}

function createServer() {
  return http.createServer((request, response) => {
    switch (request.url) {
      case '/ok':
        response.writeHead(200, { 'Content-Type': 'application/json' })
        response.end(JSON.stringify({ ok: true }))
        return
      case '/slow-headers': {
        const timer = nativeSetTimeout(() => {
          response.writeHead(200, { 'Content-Type': 'application/json' })
          response.end(JSON.stringify({ ok: true }))
        }, 250)
        response.once('close', () => clearTimeout(timer))
        return
      }
      case '/slow-success-body':
        delayedResponse(response, 200, JSON.stringify({ ok: true }), 250)
        return
      case '/slow-400-body':
        delayedResponse(response, 400, JSON.stringify({ error: { code: 'INVALID_QUERY', message: 'safe', fields: ['q'] } }), 250)
        return
      case '/slow-503-body':
        delayedResponse(response, 503, JSON.stringify({ error: { code: 'SERVICE_UNAVAILABLE', message: 'safe', fields: [] } }), 250)
        return
      case '/invalid-json':
        response.writeHead(200, { 'Content-Type': 'application/json' })
        response.end('{invalid')
        return
      case '/backend-error':
        response.writeHead(400, { 'Content-Type': 'application/json' })
        response.end(JSON.stringify({ error: { code: 'INVALID_QUERY', message: 'not exposed', fields: ['q'] } }))
        return
      case '/disconnect':
        request.socket.destroy()
        return
      case '/stores':
        response.writeHead(200, { 'Content-Type': 'application/json' })
        response.end(JSON.stringify({ items: [], next_cursor: null }))
        return
      default:
        response.writeHead(404)
        response.end()
    }
  })
}

function listen(server) {
  return new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => {
      const address = server.address()
      if (!address || typeof address === 'string') {
        reject(new Error('Mock server address is unavailable.'))
        return
      }
      resolve(`http://127.0.0.1:${address.port}`)
    })
  })
}

function close(server) {
  return new Promise((resolve, reject) => {
    server.close((error) => error ? reject(error) : resolve())
  })
}

function isKind(kind, status, backendCode, fields) {
  return (error) => {
    assert.ok(error instanceof ApiClientError)
    assert.equal(error.kind, kind)
    if (status !== undefined) assert.equal(error.status, status)
    if (backendCode !== undefined) assert.equal(error.backendCode, backendCode)
    if (fields !== undefined) assert.deepEqual(error.fields, fields)
    return true
  }
}

async function main() {
  const server = createServer()
  const previousBaseUrl = process.env.EXPO_PUBLIC_API_BASE_URL
  process.env.EXPO_PUBLIC_API_BASE_URL = await listen(server)

  try {
    assert.deepEqual(await requestJson('/ok', { timeoutMs: 1_000 }), { ok: true })

    await assert.rejects(() => requestJson('/slow-headers', { timeoutMs: 40 }), isKind('timeout'))
    await assert.rejects(() => requestJson('/slow-success-body', { timeoutMs: 40 }), isKind('timeout'))
    await assert.rejects(() => requestJson('/slow-400-body', { timeoutMs: 40 }), isKind('timeout'))
    await assert.rejects(() => requestJson('/slow-503-body', { timeoutMs: 40 }), isKind('timeout'))
    await assert.rejects(() => requestJson('/invalid-json', { timeoutMs: 1_000 }), isKind('invalid-response'))
    await assert.rejects(
      () => requestJson('/backend-error', { timeoutMs: 1_000 }),
      isKind('http', 400, 'INVALID_QUERY', ['q']),
    )
    await assert.rejects(() => requestJson('/disconnect', { timeoutMs: 1_000 }), isKind('network'))

    const callerAbort = new AbortController()
    const cancelledRequest = requestJson('/slow-success-body', { timeoutMs: 1_000, signal: callerAbort.signal })
    nativeSetTimeout(() => callerAbort.abort(), 20)
    await assert.rejects(() => cancelledRequest, isKind('cancelled'))

    let requestTimer
    let requestTimerCleared = false
    const originalSetTimeout = global.setTimeout
    const originalClearTimeout = global.clearTimeout
    global.setTimeout = (callback, delay, ...args) => {
      const timer = originalSetTimeout(callback, delay, ...args)
      if (delay === 4_321) requestTimer = timer
      return timer
    }
    global.clearTimeout = (timer) => {
      if (timer === requestTimer) requestTimerCleared = true
      return originalClearTimeout(timer)
    }
    try {
      await requestJson('/ok', { timeoutMs: 4_321 })
    } finally {
      global.setTimeout = originalSetTimeout
      global.clearTimeout = originalClearTimeout
    }
    assert.ok(requestTimer)
    assert.equal(requestTimerCleared, true)

    let expiredTimer
    let expiredTimerCleared = false
    global.setTimeout = (callback, delay, ...args) => {
      const timer = originalSetTimeout(callback, delay, ...args)
      if (delay === 41) expiredTimer = timer
      return timer
    }
    global.clearTimeout = (timer) => {
      if (timer === expiredTimer) expiredTimerCleared = true
      return originalClearTimeout(timer)
    }
    try {
      await assert.rejects(() => requestJson('/slow-success-body', { timeoutMs: 41 }), isKind('timeout'))
    } finally {
      global.setTimeout = originalSetTimeout
      global.clearTimeout = originalClearTimeout
    }
    assert.ok(expiredTimer)
    assert.equal(expiredTimerCleared, true)

    const publicPage = await fetchPublicStorePage({}, (path) => requestJson(path, { timeoutMs: 1_000 }))
    assert.deepEqual(publicPage, { items: [], nextCursor: null })

    // Backend development 모드는 명시적인 선택에서만 실제 HTTP requester를 사용합니다.
    const backendRequester = createPublicReadPreviewModeRequester({ mode: 'backend', development: true })
    assert.deepEqual(await fetchPublicStorePage({}, backendRequester), { items: [], nextCursor: null })
    await assert.rejects(() => backendRequester('/disconnect'), isKind('network'))
  } finally {
    if (previousBaseUrl === undefined) delete process.env.EXPO_PUBLIC_API_BASE_URL
    else process.env.EXPO_PUBLIC_API_BASE_URL = previousBaseUrl
    await close(server)
  }

  console.log('HTTP client timeout validation: passed')
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
