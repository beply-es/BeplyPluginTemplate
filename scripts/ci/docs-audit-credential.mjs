// Single decision point for the AI documentation audit credential.
// Every release workflow runs `validate-docs-impact.mjs --require-ai` without
// step conditions; this module decides what happens when the key is missing,
// skipped on purpose, or rejected by the provider.

export const SKIP_VARIABLE = 'BEPLY_SKIP_DOCS_AI_AUDIT'
export const RUNBOOK = 'docs/CI-CD.md#credencial-de-la-auditoría-ia-de-docs'
export const CREDENTIAL_INVALID_MESSAGE =
  `credencial de la auditoría IA inválida o revocada: rotar BEPLY_DOCS_AI_API_KEY (ver runbook ${RUNBOOK})`

const OPT_OUT_HINT =
  `Configura el secreto del repo o, solo si se decide omitir la auditoría IA, define la variable de repo ${SKIP_VARIABLE}=true.`

export function resolveDocsAiMode(env = process.env) {
  if (env[SKIP_VARIABLE] === 'true') {
    return {
      mode: 'static',
      message: `${SKIP_VARIABLE}=true en el repo: auditoría IA de docs omitida; solo se ejecuta la auditoría estática.`,
    }
  }
  const apiKey = env.BEPLY_DOCS_AI_API_KEY || env.OPENAI_API_KEY || ''
  const model = env.BEPLY_DOCS_AI_MODEL || ''
  const provider = (env.BEPLY_DOCS_AI_PROVIDER || 'openai').trim().toLowerCase()
  if (!apiKey) {
    return {
      mode: 'fail',
      message: `falta BEPLY_DOCS_AI_API_KEY: la auditoría IA de la release falla cerrada. ${OPT_OUT_HINT}`,
    }
  }
  if (!model) {
    return {
      mode: 'fail',
      message: `falta BEPLY_DOCS_AI_MODEL: la auditoría IA de la release falla cerrada. ${OPT_OUT_HINT}`,
    }
  }
  return { mode: 'ai', apiKey, model, provider }
}

export function redact(text, secrets = []) {
  let output = String(text ?? '')
  for (const secret of secrets) {
    if (typeof secret === 'string' && secret.length >= 4) {
      output = output.split(secret).join('***')
    }
  }
  // Providers sometimes echo a masked or partial key back.
  return output.replace(/\b(?:sk-[A-Za-z0-9_-]{6,}|AIza[0-9A-Za-z_-]{20,})/g, '***')
}

export function classifyProviderFailure(status, body, secrets = []) {
  const detail = redact(body, secrets).replace(/\s+/g, ' ').slice(0, 300)
  // Gemini answers an invalid key with 400 + API_KEY_INVALID instead of 401.
  if (status === 401 || status === 403 || (status === 400 && /API_KEY_INVALID/.test(String(body)))) {
    return { kind: 'credential', message: `${CREDENTIAL_INVALID_MESSAGE}. Proveedor: HTTP ${status} ${detail}` }
  }
  return { kind: 'provider', message: `la llamada al proveedor de la auditoría IA falló: HTTP ${status} ${detail}` }
}

export function annotateError(message) {
  console.error(`::error title=Auditoría IA de docs::${message}`)
  console.error(`ERROR: ${message}`)
}
