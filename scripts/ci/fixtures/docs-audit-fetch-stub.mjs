// Test-only preload (`node --import <this file>`): replaces fetch so the docs
// audit can be exercised without network. Production code has no hook for it.
const providerHosts = new Set(['api.openai.com', 'openrouter.ai', 'generativelanguage.googleapis.com'])
const status = Number(process.env.DOCS_AUDIT_STUB_PROVIDER_STATUS || 200)

globalThis.fetch = async (url, init = {}) => {
  const target = new URL(String(url))
  if (!providerHosts.has(target.hostname)) {
    return new Response('<html><body>Ayuda publicada</body></html>', { status: 200 })
  }
  const headers = new Headers(init.headers || {})
  const presented = headers.get('authorization') || headers.get('x-goog-api-key') || ''
  if (status !== 200) {
    // Some providers echo (part of) the presented key back: the script must never repeat it.
    return new Response(JSON.stringify({ error: { message: `User not found. presented=${presented}` } }), { status })
  }
  if ((init.method || 'GET').toUpperCase() === 'GET') {
    return new Response(JSON.stringify({ id: 'probe-ok', data: {} }), { status: 200 })
  }
  return new Response(JSON.stringify({
    status: 'completed',
    output: [{ type: 'message', role: 'assistant', content: [{ type: 'output_text', text: '{"passed":true,"findings":[]}' }] }],
  }), { status: 200 })
}
