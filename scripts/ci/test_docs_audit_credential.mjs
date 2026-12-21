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

const GEMINI_INVALID_KEY_BODY = JSON.stringify({
  error: {
    code: 400,
    message: 'API key not valid. Please pass a valid API key.',
    status: 'INVALID_ARGUMENT',
    details: [{ '@type': 'type.googleapis.com/google.rpc.ErrorInfo', reason: 'API_KEY_INVALID', domain: 'googleapis.com' }],
  },
})

test('Gemini 400 API_KEY_INVALID is classified as a credential error', () => {
  const failure = classifyProviderFailure(400, GEMINI_INVALID_KEY_BODY, [FAKE_KEY])
  assert.equal(failure.kind, 'credential')
  assert.ok(failure.message.startsWith(CREDENTIAL_INVALID_MESSAGE), failure.message)
  assert.match(failure.message, /HTTP 400/)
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
  assert.match(result.stdout + result.stderr, /^::warning[^:\n]*::.*BEPLY_SKIP_DOCS_AI_AUDIT=true/m)
  assert.match(result.stdout, /static/i)
}))

test('release audit: the model reporting passed:false fails the release as a content finding', () => fixture((dir) => {
  const result = run(dir, ['--require-ai'], { ...withKey(), DOCS_AUDIT_STUB_AUDIT_PASSED: 'false' })
  assert.equal(result.status, 1, result.stdout)
  assert.match(result.stderr, /AI docs audit failed/)
  assert.match(result.stderr, /La guía no explica la acción nueva/)
  assert.doesNotMatch(result.stderr, /credencial/)
  assert.doesNotMatch(result.stdout, /AI audit passed/)
}))

test('release audit: Gemini 400 API_KEY_INVALID fails with the credential message', () => fixture((dir) => {
  const result = run(dir, ['--require-ai'], {
    ...withKey({ BEPLY_DOCS_AI_PROVIDER: 'gemini', BEPLY_DOCS_AI_MODEL: 'gemini-test' }),
    DOCS_AUDIT_STUB_PROVIDER_STATUS: '400',
    DOCS_AUDIT_STUB_PROVIDER_BODY: GEMINI_INVALID_KEY_BODY,
  })
  assert.equal(result.status, 1, result.stdout)
  assert.match(result.stderr, /credencial de la auditoría IA inválida o revocada: rotar BEPLY_DOCS_AI_API_KEY/)
  assert.doesNotMatch(result.stderr, /AI docs audit failed/)
  assert.doesNotMatch(result.stdout + result.stderr, new RegExp(FAKE_KEY))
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

const PROBE_EXPECTATIONS = [
  { provider: 'openai', model: 'gpt-test', url: 'https://api.openai.com/v1/models/gpt-test', header: 'authorization' },
  { provider: 'openrouter', model: 'openrouter/test', url: 'https://openrouter.ai/api/v1/key', header: 'authorization' },
  { provider: 'gemini', model: 'gemini-test', url: 'https://generativelanguage.googleapis.com/v1beta/models/gemini-test', header: 'googApiKey' },
]

for (const expected of PROBE_EXPECTATIONS) {
  test(`probe (${expected.provider}): exactly one GET to the expected URL, key only in a header`, () => fixture((dir) => {
    const log = join(dir, 'provider-calls.jsonl')
    const result = run(dir, ['--probe-credential'], {
      ...withKey({ BEPLY_DOCS_AI_PROVIDER: expected.provider, BEPLY_DOCS_AI_MODEL: expected.model }),
      DOCS_AUDIT_STUB_CALL_LOG: log,
    })
    assert.equal(result.status, 0, result.stderr)
    const calls = readFileSync(log, 'utf8').split('\n').filter(Boolean).map((line) => JSON.parse(line))
    assert.equal(calls.length, 1, JSON.stringify(calls))
    const [call] = calls
    assert.equal(call.method, 'GET')
    assert.equal(call.url, expected.url)
    assert.doesNotMatch(call.url, /[?&]key=/)
    assert.ok(!call.url.includes(FAKE_KEY), 'the key never travels in the URL')
    if (expected.header === 'googApiKey') {
      assert.equal(call.googApiKey, FAKE_KEY)
      assert.equal(call.authorization, null)
    } else {
      assert.equal(call.authorization, `Bearer ${FAKE_KEY}`)
      assert.equal(call.googApiKey, null)
    }
  }))
}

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

function workflowJob(workflow, name) {
  const jobs = workflow.slice(workflow.indexOf('\njobs:\n'))
  const start = jobs.search(new RegExp(`^  ${name}:\\s*$`, 'm'))
  assert.ok(start >= 0, `job ${name} not found`)
  const rest = jobs.slice(start + 1)
  const next = rest.search(/^  [A-Za-z0-9_-]+:\s*$/m)
  return next >= 0 ? rest.slice(0, next) : rest
}

test('weekly probe workflow: the key-holding probe job cannot write issues; a separate alert job does', () => {
  const probe = readFileSync(join(root, '.github/workflows/docs-ai-credential-probe.yml'), 'utf8')
  const header = probe.slice(0, probe.indexOf('\njobs:\n'))
  assert.doesNotMatch(header, /issues:\s*write/, 'no workflow-wide issues: write')

  const probeJob = workflowJob(probe, 'probe')
  assert.match(probeJob, /permissions:\s*\n\s+contents: read/)
  assert.doesNotMatch(probeJob, /issues:/)
  assert.doesNotMatch(probeJob, /api\.github\.com|GITHUB_TOKEN|github\.token/)
  assert.match(probeJob, /secrets\.BEPLY_DOCS_AI_API_KEY/)
  assert.match(probeJob, /id: probe_credential/)
  assert.match(probeJob, /outputs:\s*\n\s+probe_outcome: \$\{\{ steps\.probe_credential\.outcome \}\}/)

  const alertJob = workflowJob(probe, 'alert')
  assert.match(alertJob, /needs: probe/)
  assert.match(alertJob, /if: failure\(\) && github\.event_name == 'schedule'/)
  assert.match(alertJob, /permissions:\s*\n\s+issues: write/)
  assert.doesNotMatch(alertJob, /contents:/)
  assert.doesNotMatch(alertJob, /actions\/checkout/)
  assert.doesNotMatch(alertJob, /secrets\./)
  assert.doesNotMatch(alertJob, /^\s+BEPLY_DOCS_AI_[A-Z_]+:/m, 'the alert job receives no audit credential env')
  assert.match(alertJob, /PROBE_OUTCOME: \$\{\{ needs\.probe\.outputs\.probe_outcome \}\}/)
  // The issue tells a script (credential) failure apart from a runner/checkout failure.
  assert.match(alertJob, /PROBE_OUTCOME.*== "failure"|"failure".*PROBE_OUTCOME/)
  const run = alertJob.slice(alertJob.indexOf('run: |'))
  assert.doesNotMatch(run, /\$\{\{/, 'no expressions interpolated inside run:')
})

test('weekly probe workflow exists, is scheduled and runs the probe mode', () => {
  const probe = readFileSync(join(root, '.github/workflows/docs-ai-credential-probe.yml'), 'utf8')
  assert.match(probe, /schedule:\s*\n\s*- cron: '[^']+'/)
  assert.match(probe, /workflow_dispatch:/)
  assert.match(probe, /validate-docs-impact\.mjs --probe-credential/)
  assert.match(probe, /BEPLY_SKIP_DOCS_AI_AUDIT: \$\{\{ vars\.BEPLY_SKIP_DOCS_AI_AUDIT \}\}/)
})
