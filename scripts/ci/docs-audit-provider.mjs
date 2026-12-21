// Provider endpoints for the AI documentation audit (ported from BeplyProductoPack,
// where OpenRouter and Gemini are already in use) plus the cheap credential probe.
const ENDPOINTS = Object.freeze({
  openai: 'https://api.openai.com/v1/responses',
  openrouter: 'https://openrouter.ai/api/v1/responses',
})

export const SUPPORTED_PROVIDERS = Object.freeze(['openai', 'openrouter', 'gemini'])

export function docsAuditEndpoint(provider, model = '') {
  if (provider === 'gemini') {
    const cleanModel = String(model || '').trim()
    if (!cleanModel) {
      throw new Error('Gemini documentation audit requires BEPLY_DOCS_AI_MODEL')
    }
    return `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(cleanModel)}:generateContent`
  }
  if (!Object.hasOwn(ENDPOINTS, provider)) {
    throw new Error(`Unsupported BEPLY_DOCS_AI_PROVIDER=${provider}. Supported: ${SUPPORTED_PROVIDERS.join(', ')}`)
  }
  return ENDPOINTS[provider]
}

export function docsAuditAuthHeaders(provider, apiKey) {
  return provider === 'gemini' ? { 'x-goog-api-key': apiKey } : { Authorization: `Bearer ${apiKey}` }
}

// One authenticated GET that consumes no tokens: it proves the key is accepted
// (and, where the provider allows it, that the configured model exists).
export function docsAuditProbe(provider, model = '') {
  const cleanModel = encodeURIComponent(String(model || '').trim())
  if (provider === 'openai') {
    return `https://api.openai.com/v1/models/${cleanModel}`
  }
  if (provider === 'openrouter') {
    return 'https://openrouter.ai/api/v1/key'
  }
  if (provider === 'gemini') {
    return `https://generativelanguage.googleapis.com/v1beta/models/${cleanModel}`
  }
  throw new Error(`Unsupported BEPLY_DOCS_AI_PROVIDER=${provider}. Supported: ${SUPPORTED_PROVIDERS.join(', ')}`)
}
