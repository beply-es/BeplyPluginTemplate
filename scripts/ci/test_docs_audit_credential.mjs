import { test } from 'node:test'
import assert from 'node:assert/strict'
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { spawnSync } from 'node:child_process'
import {
  CREDENTIAL_INVALID_MESSAGE,
  classifyProviderFailure,
  resolveDocsAiMode,
} from './docs-audit-credential.mjs'

const root = resolve(import.meta.dirname, '../..')
const stub = join(root, 'scripts/ci/fixtures/docs-audit-fetch-stub.mjs')
const FAKE_KEY = 'sk-test-0123456789abcdefFAKE'
const SCRIPTS = ['validate-docs-impact.mjs', 'docs-audit-credential.mjs', 'docs-audit-provider.mjs', 'docs-audit-response.mjs']

function fixture(fn) {
  const dir = mkdtempSync(join(tmpdir(), 'docs-ai-cred-'))
  const put = (path, text) => {
    mkdirSync(dirname(join(dir, path)), { recursive: true })
    writeFileSync(join(dir, path), text)
  }
  try {
    for (const script of SCRIPTS) {
      mkdirSync(join(dir, 'scripts/ci'), { recursive: true })
      cpSync(join(root, 'scripts/ci', script), join(dir, 'scripts/ci', script))
    }
    put('docs/user/modulo.md', '# Módulo\n')
    put('docs/docs-sync/impact-map.json', JSON.stringify({ impacts: [{ id: 'demo', basePage: { path: 'base.md' }, pluginPage: { path: 'docs/user/modulo.md' }, surfaces: ['demo'], changes: { actions: [], flows: [] }, tests: ['demo'] }] }))
    put('docs/docs-sync/published-pages.json', JSON.stringify({ pages: [{ id: 'demo', publishedUrl: 'https://docs.example.test/demo' }] }))
    fn(dir)
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
}

function run(dir, args, env = {}) {
  return spawnSync(process.execPath, ['--import', stub, join(dir, 'scripts/ci/validate-docs-impact.mjs'), ...args], {
    cwd: dir,
    encoding: 'utf8',
    env: {
      PATH: process.env.PATH,
      BEPLY_DOCS_AI_API_KEY: '',
      OPENAI_API_KEY: '',
      BEPLY_DOCS_AI_MODEL: '',
      BEPLY_DOCS_AI_PROVIDER: '',
      BEPLY_SKIP_DOCS_AI_AUDIT: '',
      ...env,
    },
  })
}

const withKey = (extra = {}) => ({ BEPLY_DOCS_AI_API_KEY: FAKE_KEY, BEPLY_DOCS_AI_MODEL: 'gpt-test', ...extra })

// --- Pure decisions ---------------------------------------------------------

test('a missing key fails closed with an actionable message (no silent static fallback)', () => {
  const decision = resolveDocsAiMode({})
  assert.equal(decision.mode, 'fail')
  assert.match(decision.message, /BEPLY_DOCS_AI_API_KEY/)
  assert.match(decision.message, /BEPLY_SKIP_DOCS_AI_AUDIT=true/)
})

test('a missing model also fails closed', () => {
  const decision = resolveDocsAiMode({ BEPLY_DOCS_AI_API_KEY: FAKE_KEY })
  assert.equal(decision.mode, 'fail')
  assert.match(decision.message, /BEPLY_DOCS_AI_MODEL/)
  assert.doesNotMatch(decision.message, new RegExp(FAKE_KEY))
})

test('only the exact repo variable BEPLY_SKIP_DOCS_AI_AUDIT=true keeps the static path', () => {
  assert.equal(resolveDocsAiMode({ BEPLY_SKIP_DOCS_AI_AUDIT: 'true' }).mode, 'static')
  assert.equal(resolveDocsAiMode({ BEPLY_SKIP_DOCS_AI_AUDIT: 'true', ...withKey() }).mode, 'static')
  for (const value of ['', 'false', 'TRUE', '1', 'yes']) {
    assert.equal(resolveDocsAiMode({ BEPLY_SKIP_DOCS_AI_AUDIT: value }).mode, 'fail', value)
  }
})

test('key and model select the AI path with the default provider', () => {
  const decision = resolveDocsAiMode(withKey())
  assert.equal(decision.mode, 'ai')
  assert.equal(decision.provider, 'openai')
  assert.equal(decision.model, 'gpt-test')
})

for (const status of [401, 403]) {
  test(`HTTP ${status} is classified as a revoked credential, never echoing the key`, () => {
    const failure = classifyProviderFailure(status, `{"error":{"message":"User not found. ${FAKE_KEY}"}}`, [FAKE_KEY])
    assert.equal(failure.kind, 'credential')
    assert.ok(failure.message.startsWith(CREDENTIAL_INVALID_MESSAGE), failure.message)
    assert.match(CREDENTIAL_INVALID_MESSAGE, /credencial de la auditoría IA inválida o revocada: rotar BEPLY_DOCS_AI_API_KEY \(ver runbook/)
    assert.doesNotMatch(failure.message, new RegExp(FAKE_KEY))
  })
}

test('other provider failures are not reported as credential problems', () => {
  for (const status of [400, 429, 500, 503]) {
    const failure = classifyProviderFailure(status, `boom ${FAKE_KEY}`, [FAKE_KEY])
    assert.equal(failure.kind, 'provider', String(status))
    assert.doesNotMatch(failure.message, /credencial/)
    assert.doesNotMatch(failure.message, new RegExp(FAKE_KEY))
  }
})

// --- Release audit (--require-ai) end to end ---------------------------------

for (const status of [401, 403]) {
  test(`release audit: provider ${status} fails with the credential message, not as a content finding`, () => fixture((dir) => {
    const result = run(dir, ['--require-ai'], { ...withKey(), DOCS_AUDIT_STUB_PROVIDER_STATUS: String(status) })
    assert.equal(result.status, 1, result.stdout)
    assert.match(result.stderr, /credencial de la auditoría IA inválida o revocada: rotar BEPLY_DOCS_AI_API_KEY/)
    assert.match(result.stderr, /::error/)
    assert.doesNotMatch(result.stderr, /AI docs audit failed/)
    assert.doesNotMatch(result.stdout + result.stderr, new RegExp(FAKE_KEY))
  }))
}

test('release audit: a missing key fails closed instead of falling back to static', () => fixture((dir) => {
  const result = run(dir, ['--require-ai'])
  assert.equal(result.status, 1, result.stdout)
  assert.match(result.stderr, /BEPLY_DOCS_AI_API_KEY/)
  assert.match(result.stderr, /BEPLY_SKIP_DOCS_AI_AUDIT=true/)
  assert.doesNotMatch(result.stdout, /passed/)
}))

test('release audit: BEPLY_SKIP_DOCS_AI_AUDIT=true runs the static audit with a visible warning', () => fixture((dir) => {
  const result = run(dir, ['--require-ai'], { BEPLY_SKIP_DOCS_AI_AUDIT: 'true' })
  assert.equal(result.status, 0, result.stderr)
  assert.match(result.stdout + result.stderr, /::warning::.*BEPLY_SKIP_DOCS_AI_AUDIT/)
  assert.match(result.stdout, /static/i)
}))

test('release audit: a valid credential still runs the AI audit', () => fixture((dir) => {
  const result = run(dir, ['--require-ai'], withKey())
  assert.equal(result.status, 0, result.stderr)
  assert.match(result.stdout, /Docs impact and AI audit passed/)
}))

// --- Weekly credential probe -------------------------------------------------

test('probe: a live credential passes with one minimal call', () => fixture((dir) => {
  for (const provider of ['openai', 'openrouter', 'gemini']) {
    const result = run(dir, ['--probe-credential'], withKey({ BEPLY_DOCS_AI_PROVIDER: provider }))
    assert.equal(result.status, 0, `${provider}: ${result.stderr}`)
    assert.doesNotMatch(result.stdout + result.stderr, new RegExp(FAKE_KEY))
  }
}))

for (const status of [401, 403]) {
  test(`probe: provider ${status} reports the revoked credential`, () => fixture((dir) => {
    const result = run(dir, ['--probe-credential'], { ...withKey(), DOCS_AUDIT_STUB_PROVIDER_STATUS: String(status) })
    assert.equal(result.status, 1)
    assert.match(result.stderr, /credencial de la auditoría IA inválida o revocada/)
    assert.doesNotMatch(result.stdout + result.stderr, new RegExp(FAKE_KEY))
  }))
}

test('probe: a missing key fails closed', () => fixture((dir) => {
  const result = run(dir, ['--probe-credential'])
  assert.equal(result.status, 1)
  assert.match(result.stderr, /BEPLY_DOCS_AI_API_KEY/)
}))

// --- Workflow wiring ---------------------------------------------------------

test('release workflow has one unconditional audit step that receives the repo skip variable', () => {
  const release = readFileSync(join(root, '.github/workflows/release.yml'), 'utf8')
  const job = release.slice(release.indexOf('docs_release_audit:'), release.indexOf('publish_immutable_candidate:'))
  assert.equal((job.match(/validate-docs-impact\.mjs/g) || []).length, 1, job)
  assert.match(job, /BEPLY_SKIP_DOCS_AI_AUDIT: \$\{\{ vars\.BEPLY_SKIP_DOCS_AI_AUDIT \}\}/)
  const steps = job.slice(job.indexOf('steps:'))
  assert.doesNotMatch(steps, /^\s+if:/m, 'the audit decision lives in the script, not in step conditions')
})

test('weekly probe workflow exists, is scheduled and runs the probe mode', () => {
  const probe = readFileSync(join(root, '.github/workflows/docs-ai-credential-probe.yml'), 'utf8')
  assert.match(probe, /schedule:\s*\n\s*- cron: '[^']+'/)
  assert.match(probe, /workflow_dispatch:/)
  assert.match(probe, /validate-docs-impact\.mjs --probe-credential/)
  assert.match(probe, /BEPLY_SKIP_DOCS_AI_AUDIT: \$\{\{ vars\.BEPLY_SKIP_DOCS_AI_AUDIT \}\}/)
})

test('template sync distributes the new audit modules and the probe workflow', () => {
  const sync = JSON.parse(readFileSync(join(root, '.beply/template-sync.json'), 'utf8'))
  for (const path of [
    'scripts/ci/docs-audit-credential.mjs',
    'scripts/ci/docs-audit-provider.mjs',
    'scripts/ci/docs-audit-response.mjs',
    'scripts/ci/test_docs_audit_credential.mjs',
    'scripts/ci/fixtures/docs-audit-fetch-stub.mjs',
    '.github/workflows/docs-ai-credential-probe.yml',
  ]) assert.ok(sync.overwrite.includes(path), path)
})
