import {
  DEV_FRONTEND_ORIGIN, REVIEW_API_PREFIX, REVIEW_IMAGE_NAMES, REVIEW_IMAGES, REVIEW_RESULT_PATH,
} from '../src/features/ownerApi/archiveReviewTarget.ts'

const backend = 'https://unpledged-preschool-twenty.ngrok-free.dev'
const allowedPaths = new Map<string, string>([[REVIEW_RESULT_PATH, 'application/json']])
for (const name of REVIEW_IMAGE_NAMES) allowedPaths.set(`${REVIEW_RESULT_PATH}/assets/${name}`, REVIEW_IMAGES[name].contentType)

const privateHeaders = { 'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff' }
const upstreamErrors = new Map([
  [401, 'AUTHENTICATION_REQUIRED'], [403, 'JOB_NOT_FOUND'], [404, 'JOB_NOT_FOUND'],
])

function error(status: number, code: string, headers: Record<string, string> = {}) {
  return Response.json({ error: { code, fields: [] } }, { status, headers: { ...privateHeaders, ...headers } })
}

export default {
  async fetch(request: Request, env: { ASSETS: { fetch: (request: Request) => Promise<Response> } }): Promise<Response> {
    const url = new URL(request.url)
    if (url.pathname !== REVIEW_API_PREFIX && !url.pathname.startsWith(`${REVIEW_API_PREFIX}/`)) return env.ASSETS.fetch(request)
    const path = url.pathname.slice(REVIEW_API_PREFIX.length)
    const accept = allowedPaths.get(path)
    if (!accept || url.origin !== DEV_FRONTEND_ORIGIN || url.search) return error(404, 'JOB_NOT_FOUND')
    if (request.method !== 'GET') return error(405, 'METHOD_NOT_ALLOWED', { Allow: 'GET' })
    const token = request.headers.get('Authorization')
    if (!token || token.length > 16391 || !/^Bearer [A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/u.test(token)) {
      return error(401, 'AUTHENTICATION_REQUIRED', { 'WWW-Authenticate': 'Bearer' })
    }
    try {
      const response = await fetch(`${backend}${path}`, {
        method: 'GET', redirect: 'manual', cache: 'no-store', signal: AbortSignal.timeout(11_000),
        headers: { Accept: accept, 'Accept-Encoding': 'identity', Authorization: token, 'ngrok-skip-browser-warning': '1' },
      })
      const contentType = response.headers.get('Content-Type')?.split(';', 1)[0].trim().toLowerCase()
      if (response.status !== 200 || contentType !== accept) {
        await response.body?.cancel()
        const code = upstreamErrors.get(response.status)
        if (code) return error(response.status, code, response.status === 401 ? { 'WWW-Authenticate': 'Bearer' } : {})
        const retryAfter = response.headers.get('Retry-After')
        return error(503, 'SERVICE_UNAVAILABLE', retryAfter ? { 'Retry-After': retryAfter } : {})
      }
      const headers = new Headers(privateHeaders)
      for (const name of ['Content-Type', 'Content-Length']) {
        const value = response.headers.get(name)
        if (value !== null) headers.set(name, value)
      }
      return new Response(response.body, { status: response.status, headers })
    } catch {
      return error(503, 'SERVICE_UNAVAILABLE')
    }
  },
}
