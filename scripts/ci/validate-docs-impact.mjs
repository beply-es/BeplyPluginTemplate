#!/usr/bin/env node
import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { execFileSync } from 'node:child_process'
import { annotateError, classifyProviderFailure, resolveDocsAiMode } from './docs-audit-credential.mjs'
import { docsAuditAuthHeaders, docsAuditEndpoint, docsAuditProbe } from './docs-audit-provider.mjs'
import { parseDocsAuditResponse } from './docs-audit-response.mjs'

const root = process.cwd()
const requireAi = process.argv.includes('--require-ai')
const errors = []

if (process.argv.includes('--probe-credential')) {
  await probeCredential()
  process.exit(0)
}

function fail(message) {
  errors.push(message)
}

function readJson(path) {
  const absolute = resolve(root, path)
  if (!existsSync(absolute)) {
    fail(`Missing ${path}`)
    return {}
  }

  try {
    return JSON.parse(readFileSync(absolute, 'utf8'))
  } catch (error) {
    fail(`Invalid JSON in ${path}: ${error.message}`)
    return {}
  }
}

function changedFiles() {
  const base = process.env.DOCS_AUDIT_BASE_REF || 'origin/main'
  const collected = new Set()

  function collect(args) {
    try {
      const output = execFileSync('git', args, {
        cwd: root,
        encoding: 'utf8',
        stdio: ['ignore', 'pipe', 'ignore'],
      })
      for (const file of output.split(/\r?\n/).filter(Boolean)) {
        collected.add(file)
      }
    } catch {
      // Ignore unavailable refs in local scaffolding checkouts.
    }
  }

  collect(['diff', '--name-only', `${base}...HEAD`])
  collect(['diff', '--name-only'])
  collect(['diff', '--name-only', '--cached'])
  collect(['ls-files', '--others', '--exclude-standard'])

  if (collected.size > 0) {
    return [...collected]
  }

  try {
    return execFileSync('git', ['show', '--name-only', '--pretty=format:', 'HEAD'], {
      cwd: root,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).split(/\r?\n/).filter(Boolean)
  } catch {
    return []
  }
}

const functionalPattern = /^(Controller|Extension|Lib|Model|Table|View|XMLView|Assets|Tools|Init\.php|facturascripts\.ini)/
const docsPattern = /^(docs|README\.md|CHANGELOG\.md)/

const files = changedFiles()
const functionalChanges = files.filter((file) => functionalPattern.test(file))
const docsChanges = files.filter((file) => docsPattern.test(file))

const impactMap = readJson('docs/docs-sync/impact-map.json')
const publishedPages = readJson('docs/docs-sync/published-pages.json')
const impacts = Array.isArray(impactMap.impacts) ? impactMap.impacts : []
const pages = Array.isArray(publishedPages.pages) ? publishedPages.pages : []

if (functionalChanges.length > 0 && impacts.length === 0) {
  fail('Functional changes detected but docs impact map has no entries')
}

for (const impact of impacts) {
  if (!impact.id) {
    fail('Docs impact entry without id')
    continue
  }
  if (!impact.basePage?.path) {
    fail(`Docs impact ${impact.id} missing basePage.path`)
  }
  if (!impact.pluginPage?.path) {
    fail(`Docs impact ${impact.id} missing pluginPage.path`)
  } else if (!existsSync(resolve(root, impact.pluginPage.path))) {
    fail(`Docs impact ${impact.id} references missing plugin page ${impact.pluginPage.path}`)
  }
  if (!Array.isArray(impact.surfaces) || impact.surfaces.length === 0) {
    fail(`Docs impact ${impact.id} must list affected surfaces`)
  }
  if (!impact.changes || !Array.isArray(impact.changes.actions) || !Array.isArray(impact.changes.flows)) {
    fail(`Docs impact ${impact.id} must describe actions and flows`)
  }
  if (!Array.isArray(impact.tests) || impact.tests.length === 0) {
    fail(`Docs impact ${impact.id} must link tests`)
  }
  if ((requireAi || impact.status !== 'in_preparation') && !pages.some((page) => page.id === impact.id && page.publishedUrl)) {
    fail(`Docs impact ${impact.id} has no published page URL`)
  }
}

if (functionalChanges.length > 0 && docsChanges.length === 0) {
  fail(`Functional changes need docs changes. Functional files: ${functionalChanges.join(', ')}`)
}

if (errors.length > 0) {
  for (const error of errors) {
    console.error(`ERROR: ${error}`)
  }
  process.exit(1)
}

let summary = 'Docs impact validation passed.'
if (requireAi) {
  const decision = resolveDocsAiMode(process.env)
  if (decision.mode === 'fail') {
    annotateError(decision.message)
    process.exit(1)
  }
  if (decision.mode === 'static') {
    console.log(`::warning title=Auditoría IA de docs omitida::${decision.message}`)
    summary = 'Docs impact static audit passed (AI audit skipped by repo variable).'
  } else {
    await runAiAudit({ files, functionalChanges, impacts, pages }, decision)
    summary = 'Docs impact and AI audit passed.'
  }
}

console.log(summary)

async function probeCredential() {
  const decision = resolveDocsAiMode(process.env)
  if (decision.mode === 'fail') {
    annotateError(decision.message)
    process.exit(1)
  }
  if (decision.mode === 'static') {
    console.log(`::warning title=Auditoría IA de docs omitida::${decision.message}`)
    return
  }
  const { apiKey, model, provider } = decision
  let url
  try { url = docsAuditProbe(provider, model) }
  catch (error) { annotateError(error.message); process.exit(1) }
  let response
  try {
    response = await fetch(url, { method: 'GET', headers: docsAuditAuthHeaders(provider, apiKey) })
  } catch (error) {
    annotateError(`no se pudo contactar con el proveedor de la auditoría IA (${provider}): ${error.message}`)
    process.exit(1)
  }
  if (!response.ok) {
    const failure = classifyProviderFailure(response.status, await response.text(), [apiKey])
    const message = response.status === 404 && failure.kind === 'provider'
      ? `el modelo BEPLY_DOCS_AI_MODEL no existe para el proveedor ${provider}: ${failure.message}`
      : failure.message
    annotateError(message)
    process.exit(1)
  }
  console.log(`Credencial de la auditoría IA válida (proveedor ${provider}).`)
}

async function runAiAudit({ files, functionalChanges, impacts, pages }, { apiKey, model, provider }) {
  let endpoint
  try { endpoint = docsAuditEndpoint(provider, model) }
  catch (error) { annotateError(error.message); process.exit(1) }

  const publishedSnapshots = []
  for (const page of pages) {
    for (const key of ['publishedUrl', 'baseUrl']) {
      if (!page[key]) {
        continue
      }
      publishedSnapshots.push({
        id: page.id,
        url: page[key],
        content: await fetchPublishedPage(page[key]),
      })
    }
  }

  const prompt = [
    'You are auditing Spanish user documentation for a FacturaScripts plugin release.',
    'Return only JSON with shape {"passed": boolean, "findings": string[]}.',
    'Fail if functional changes are not documented in plugin docs, base docs impact map, and published docs snapshots.',
    '',
    `Changed files: ${JSON.stringify(files)}`,
    `Functional changes: ${JSON.stringify(functionalChanges)}`,
    `Impact map: ${JSON.stringify(impacts)}`,
    `Published pages: ${JSON.stringify(pages)}`,
    `Published docs snapshots: ${JSON.stringify(publishedSnapshots)}`,
    '',
    'Plugin docs:',
    readFileIfExists('docs/user/modulo.md'),
    '',
    'UI coverage:',
    readFileIfExists('docs/testing/ui-coverage-matrix.json'),
  ].join('\n')

  const body = provider === 'gemini'
    ? { contents: [{ role: 'user', parts: [{ text: prompt }] }], generationConfig: { responseMimeType: 'application/json' } }
    : { model, input: prompt }
  const response = await fetch(endpoint, {
    method: 'POST',
    headers: { ...docsAuditAuthHeaders(provider, apiKey), 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })

  if (!response.ok) {
    // 401/403 is a revoked credential, not a documentation finding.
    annotateError(classifyProviderFailure(response.status, await response.text(), [apiKey]).message)
    process.exit(1)
  }

  let parsed
  try { parsed = parseDocsAuditResponse(await response.json()) }
  catch (error) { annotateError(error.message); process.exit(1) }
  if (parsed.passed !== true) {
    console.error(`ERROR: AI docs audit failed: ${JSON.stringify(parsed.findings)}`)
    process.exit(1)
  }
}

async function fetchPublishedPage(url) {
  const response = await fetch(url, {
    headers: {
      Accept: 'text/html,application/json,text/plain;q=0.9,*/*;q=0.8',
      'User-Agent': 'beply-plugin-docs-audit/1.0',
    },
  })

  if (!response.ok) {
    console.error(`ERROR: Published docs URL failed: ${url} HTTP ${response.status}`)
    process.exit(1)
  }

  const text = await response.text()
  return text.replace(/\s+/g, ' ').slice(0, 12000)
}

function readFileIfExists(path) {
  const absolute = resolve(root, path)
  return existsSync(absolute) ? readFileSync(absolute, 'utf8') : ''
}
