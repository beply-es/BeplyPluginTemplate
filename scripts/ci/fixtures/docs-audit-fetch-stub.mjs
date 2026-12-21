// Test-only preload (`node --import <this file>`): replaces fetch so the docs
// audit can be exercised without network. Production code has no hook for it.
//
// Knobs (all optional, test-only):
//   DOCS_AUDIT_STUB_PROVIDER_STATUS  HTTP status for provider calls (default 200)
//   DOCS_AUDIT_STUB_PROVIDER_BODY    raw error body for a non-200 provider call
//   DOCS_AUDIT_STUB_AUDIT_PASSED     "false" makes the AI audit report passed:false
//   DOCS_AUDIT_STUB_CALL_LOG         file where every provider call is appended as one JSON line
import { appendFileSync } from 'node:fs'

const providerHosts = new Set(['api.openai.com', 'openrouter.ai', 'generativelanguage.googleapis.com'])
const status = Number(process.env.DOCS_AUDIT_STUB_PROVIDER_STATUS || 200)
const callLog = process.env.DOCS_AUDIT_STUB_CALL_LOG || ''
const auditPassed = process.env.DOCS_AUDIT_STUB_AUDIT_PASSED !== 'false'

globalThis.fetch = async (url, init = {}) => {
  const target = new URL(String(url))
  if (!providerHosts.has(target.hostname)) {
    return new Response('<html><body>Ayuda publicada</body></html>', { status: 200 })
  }
  const method = (init.method || 'GET').toUpperCase()
  const headers = new Headers(init.headers || {})
  const presented = headers.get('authorization') || headers.get('x-goog-api-key') || ''
  if (callLog) {
    appendFileSync(callLog, `${JSON.stringify({
      method,
      url: target.href,
      authorization: headers.get('authorization'),
      googApiKey: headers.get('x-goog-api-key'),
    })}\n`)
  }
  if (status !== 200) {
    // Some providers echo (part of) the presented key back: the script must never repeat it.
    const body = process.env.DOCS_AUDIT_STUB_PROVIDER_BODY
      || JSON.stringify({ error: { message: `User not found. presented=${presented}` } })
    return new Response(body, { status })
  }
  if (method === 'GET') {
    return new Response(JSON.stringify({ id: 'probe-ok', data: {} }), { status: 200 })
  }
  const report = auditPassed
    ? '{"passed":true,"findings":[]}'
    : '{"passed":false,"findings":["La guía no explica la acción nueva"]}'
  return new Response(JSON.stringify({
    status: 'completed',
    output: [{ type: 'message', role: 'assistant', content: [{ type: 'output_text', text: report }] }],
  }), { status: 200 })
}
