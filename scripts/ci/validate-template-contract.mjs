#!/usr/bin/env node
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const root = process.cwd()
const errors = []

function fail(message) {
  errors.push(message)
}

function requireFile(path) {
  if (!existsSync(resolve(root, path))) {
    fail(`Missing required file: ${path}`)
  }
}

function readJson(path) {
  requireFile(path)
  try {
    return JSON.parse(readFileSync(resolve(root, path), 'utf8'))
  } catch (error) {
    fail(`Invalid JSON in ${path}: ${error.message}`)
    return {}
  }
}

function parseIni(path) {
  const data = readFileSync(resolve(root, path), 'utf8')
  const result = {}
  for (const line of data.split(/\r?\n/)) {
    const match = line.match(/^\s*([A-Za-z0-9_]+)\s*=\s*(.*?)\s*$/)
    if (match) {
      result[match[1]] = match[2].replace(/^['"]|['"]$/g, '')
    }
  }
  return result
}

for (const path of [
  'AGENTS.md',
  'README.md',
  'facturascripts.ini',
  '.beply/facturascripts-matrix.json',
  'scripts/ci/read-facturascripts-matrix.mjs',
  '.beply/template-lock.json',
  '.beply/template-sync.json',
  'Tools/README.md',
  'docs/CODEX-WORKFLOW.md',
  'docs/TESTING.md',
  'docs/FACTURASCRIPTS-STYLE-GUIDE.md',
  'docs/DOCUMENTATION-GOVERNANCE.md',
  'docs/AI-TOOLS-MANIFEST.md',
  'docs/ROM-COPY-CLEANROOM.md',
  'docs/TEMPLATE-SYNC.md',
  'docs/CI-CD.md',
  'docs/user/modulo.md',
  'docs/docs-sync/impact-map.json',
  'docs/docs-sync/published-pages.json',
  'docs/testing/ui-coverage-matrix.json',
  'tests/e2e/smoke.spec.ts',
  'phpunit.unit.xml.dist',
  'phpunit.runtime.xml.dist',
  'scripts/ci/build_plugin_zip.py',
  'scripts/ci/build_plugin_artifact_attestation.mjs',
  'scripts/ci/immutable_plugin_contract.py',
  'scripts/ci/test_immutable_plugin_contract.py',
  'scripts/template/sync-template.mjs',
]) {
  requireFile(path)
}

const ini = parseIni('facturascripts.ini')
const isTemplate = ini.name === 'BeplyPluginTemplate'
if (isTemplate) {
  for (const path of [
    '.github/workflows/reusable-immutable-plugin-candidate.yml',
    '.github/workflows/reusable-promote-immutable-plugin-candidate.yml',
    '.github/workflows/promote-prod.yml',
  ]) {
    requireFile(path)
  }
}
if (!/^\d+\.\d+$/.test(ini.version || '')) {
  fail('facturascripts.ini version must use X.Y format')
}
// The tenant runtime is php:8.2-fpm-alpine; the backend refuses a release
// whose min_php exceeds it (PLUGIN_MIN_PHP_EXCEEDS_RUNTIME).
const RUNTIME_PHP = [8, 2]
const minPhp = /^(\d+)\.(\d+)$/.exec(ini.min_php || '')
if (!minPhp) {
  fail('facturascripts.ini min_php must use X.Y format')
} else if (Number(minPhp[1]) > RUNTIME_PHP[0] || (Number(minPhp[1]) === RUNTIME_PHP[0] && Number(minPhp[2]) > RUNTIME_PHP[1])) {
  fail(`facturascripts.ini min_php must not exceed the tenant runtime PHP ${RUNTIME_PHP.join('.')}`)
}

const matrix = readJson('.beply/facturascripts-matrix.json')
const supported = Array.isArray(matrix.supported) ? matrix.supported : []
const requiredRefs = supported.filter((item) => item?.required === true).map((item) => item.ref)
if (requiredRefs.length === 0) fail('FacturaScripts matrix must require at least one ref')
if (requiredRefs.some((ref) => typeof ref !== 'string' || !/^v\d{4}\.\d{1,3}$/.test(ref))) fail('FacturaScripts required refs must use vYYYY.N format')
if (new Set(requiredRefs).size !== requiredRefs.length) fail('FacturaScripts required refs must be unique')
if (!requiredRefs.includes(matrix.defaultRef)) fail('FacturaScripts defaultRef must be required')
if (isTemplate && matrix.defaultRef !== 'v2025.71') {
  fail('FacturaScripts defaultRef must be v2025.71 (core de PROD de Beply) until the matrix is intentionally updated')
}

const templateLock = readJson('.beply/template-lock.json')
if (templateLock.template !== 'beply-es/BeplyPluginTemplate') {
  fail('template-lock template must be beply-es/BeplyPluginTemplate')
}
if (isTemplate && templateLock.version !== ini.version) {
  fail('template-lock version must match facturascripts.ini')
}
if (isTemplate && templateLock.ref !== `v${ini.version}`) {
  fail('template-lock ref must be the tag of facturascripts.ini version')
}

const templateSync = readJson('.beply/template-sync.json')
if (isTemplate && templateSync.defaultRef !== `v${ini.version}`) {
  fail('template-sync defaultRef must be the tag of facturascripts.ini version')
}
if (isTemplate && !new RegExp(`^## v${ini.version.replace('.', '\\.')} - \\d{4}-\\d{2}-\\d{2}$`, 'm').test(readFileSync(resolve(root, 'CHANGELOG.md'), 'utf8'))) {
  fail('CHANGELOG.md must have a dated section for the template version')
}
if (!Array.isArray(templateSync.overwrite) || !Array.isArray(templateSync.createIfMissing) || !Array.isArray(templateSync.neverOverwrite)) {
  fail('template-sync must declare overwrite, createIfMissing and neverOverwrite arrays')
}
for (const forbidden of ['Init.php', 'Tools/manifest.json', 'docs/user/', 'docs/docs-sync/impact-map.json', 'docs/testing/ui-coverage-matrix.json']) {
  if (!templateSync.neverOverwrite.includes(forbidden)) {
    fail(`template-sync neverOverwrite must include ${forbidden}`)
  }
}
for (const forbidden of templateSync.neverOverwrite || []) {
  if ((templateSync.overwrite || []).includes(forbidden)) {
    fail(`template-sync cannot overwrite protected path ${forbidden}`)
  }
}
for (const adapter of ['.github/workflows/release.yml', '.github/workflows/promote-prod.yml']) {
  if ((templateSync.overwrite || []).includes(adapter)) {
    fail(`template-sync must not overwrite product release adapter ${adapter}`)
  }
  if (!(templateSync.createIfMissing || []).includes(adapter)) {
    fail(`template-sync must create missing release adapter ${adapter}`)
  }
}
if (isTemplate) {
  for (const workflow of ['.github/workflows/reusable-immutable-plugin-candidate.yml', '.github/workflows/reusable-promote-immutable-plugin-candidate.yml']) {
    if (!(templateSync.overwrite || []).includes(workflow)) {
      fail(`template-sync must overwrite reusable workflow ${workflow}`)
    }
  }
  // Política común de cores (BEP-4357): PROD, última estable y 2026.8, todos obligatorios.
  for (const ref of ['v2025.71', 'v2026.72', 'v2026.8']) {
    if (!requiredRefs.includes(ref)) {
      fail(`FacturaScripts matrix must require ${ref}`)
    }
  }
}

// BEP-4389: con el contrato beply.tools/v1 (Lib/BeplyToolProvider.php) el manifiesto
// antiguo vacío se borra; sin ese proveedor el manifiesto sigue siendo obligatorio.
const hasModernToolProvider = existsSync(resolve(root, 'Lib/BeplyToolProvider.php'))
if (!existsSync(resolve(root, 'Tools/manifest.json')) && (isTemplate || !hasModernToolProvider)) {
  requireFile('Tools/manifest.json')
}
const toolsManifest = existsSync(resolve(root, 'Tools/manifest.json'))
  ? readJson('Tools/manifest.json')
  : { schemaVersion: 'beply.facturascripts-plugin-tools.v1', plugin: { name: ini.name }, executionPolicy: { humanReviewRequired: true }, tools: [], toolPacks: [], runtimeTools: [] }
if (toolsManifest.schemaVersion !== 'beply.facturascripts-plugin-tools.v1') {
  fail('Tools/manifest.json schemaVersion is invalid')
}
if (toolsManifest.plugin?.name !== ini.name) {
  fail('Tools/manifest.json plugin.name must match facturascripts.ini')
}
if (toolsManifest.executionPolicy?.humanReviewRequired !== true) {
  fail('Tools execution policy must require human review by default')
}
const toolListKeys = ['tools', 'toolPacks', 'runtimeTools']
for (const key of toolListKeys) {
  const value = toolsManifest[key]
  if (value !== undefined && value !== null && !Array.isArray(value)) {
    fail(`Tools/manifest.json ${key} must be an array`)
  }
}
const declaresTools = toolListKeys.some((key) => {
  const value = toolsManifest[key]
  if (Array.isArray(value)) return value.length > 0
  return value !== undefined && value !== null && typeof value === 'object' && Object.keys(value).length > 0
})
if (isTemplate || declaresTools) {
  requireFile('Lib/BeplyAgentToolProvider.php')
}
if (isTemplate) {
  requireFile('Lib/TemplateToolsManifest.php')
}
for (const tool of (Array.isArray(toolsManifest.runtimeTools) ? toolsManifest.runtimeTools : [])) {
  if (!tool.name || !tool.toolType || !tool.parameters) {
    fail(`Runtime tool is missing name/toolType/parameters: ${JSON.stringify(tool)}`)
  }
  if (tool.parameters?.additionalProperties !== false) {
    fail(`Runtime tool ${tool.name} must set parameters.additionalProperties=false`)
  }
}

const impactMap = readJson('docs/docs-sync/impact-map.json')
if (!Array.isArray(impactMap.impacts) || impactMap.impacts.length === 0) {
  fail('docs/docs-sync/impact-map.json must contain at least one impact entry')
}
for (const impact of impactMap.impacts || []) {
  if (!impact.id || !impact.basePage?.path || !impact.pluginPage?.path) {
    fail(`Docs impact entry is incomplete: ${JSON.stringify(impact)}`)
  }
  if (impact.pluginPage?.path && !existsSync(resolve(root, impact.pluginPage.path))) {
    fail(`Docs impact plugin page does not exist: ${impact.pluginPage.path}`)
  }
}

const coverage = readJson('docs/testing/ui-coverage-matrix.json')
for (const surface of coverage.surfaces || []) {
  for (const control of surface.controls || []) {
    if (!control.id || !control.label || !control.type) {
      fail(`UI coverage control is incomplete in ${surface.id}`)
    }
    if (!Array.isArray(control.testIds) || control.testIds.length === 0) {
      fail(`UI coverage control ${control.id} has no testIds`)
    }
  }
}

const releaseWorkflow = readFileSync(resolve(root, '.github/workflows/release.yml'), 'utf8')
const testsWorkflow = readFileSync(resolve(root, '.github/workflows/tests.yml'), 'utf8')
if (/paths-ignore:/.test(releaseWorkflow)) {
  fail('Release workflow must not ignore docs/tests paths; docs are part of the release contract')
}
// TAREA-371 + BEP-5238: no plugin job may run on GitHub-hosted runners, and no variable
// may move one there without a PR (`vars.X || 'arc-runner-set'` could). Only
// the public template itself keeps its free hosted CI, by repository name.
// Secret-free test jobs route PR/branch runs to the shared `ci-comun` pool (with tag
// and opt-out fallback to `arc-runner-set`); any job referencing secrets (including
// dynamic `secrets[...]`, `CODECOV_TOKEN`, or R2/S3 credentials) as well as release,
// promote, hygiene (denylist) and credential probe workflows remain pinned to Hetzner ARC.
const ARC_ONLY_RUNNER = "${{ vars.BEPLY_GHA_RUNNER == 'arc-runner-prio' && 'arc-runner-prio' || 'arc-runner-set' }}"
const CI_COMUN_RUNNER = "${{ github.ref_type != 'tag' && vars.BEPLY_GHA_CI_COMUN != 'off' && 'ci-comun' || 'arc-runner-set' }}"
const TEMPLATE_TESTS_RUNNER = "${{ github.repository == 'beply-es/BeplyPluginTemplate' && 'ubuntu-24.04' || github.ref_type != 'tag' && vars.BEPLY_GHA_CI_COMUN != 'off' && 'ci-comun' || 'arc-runner-set' }}"
const TEMPLATE_ARC_RUNNER = "${{ github.repository == 'beply-es/BeplyPluginTemplate' && 'ubuntu-24.04' || vars.BEPLY_GHA_RUNNER == 'arc-runner-prio' && 'arc-runner-prio' || 'arc-runner-set' }}"
const REUSABLE_TEST_WORKFLOWS = new Set([
  'reusable-plugin-quality.yml',
  'reusable-plugin-e2e.yml',
  'reusable-plugin-coexistence.yml',
])
const SENSITIVE_SECRET_RE = /\bsecrets\b|\bCODECOV_TOKEN\b|\bCI_EVIDENCE_S3_[A-Z0-9_]*\b|\bR2_(?:ACCESS_KEY_ID|SECRET_ACCESS_KEY|WRITE_[A-Z0-9_]+|API_TOKEN)\b|\bCLOUDFLARE_R2_[A-Z0-9_]+\b|\bupload-ci-evidence-r2\b/i
const workflowsDir = resolve(root, '.github/workflows')
for (const file of readdirSync(workflowsDir).filter((name) => /\.ya?ml$/.test(name)).sort()) {
  const lines = readFileSync(resolve(workflowsDir, file), 'utf8').split('\n')
  const jobBlocks = []
  let inJobs = false
  let currentJob = null
  lines.forEach((line, index) => {
    if (/^jobs:\s*$/.test(line)) {
      inJobs = true
      currentJob = null
      return
    }
    if (inJobs && /^[A-Za-z0-9_-]+:/.test(line)) {
      inJobs = false
      currentJob = null
      return
    }
    if (inJobs) {
      const jobHeader = line.match(/^  ([A-Za-z0-9_-]+):\s*$/)
      if (jobHeader) {
        currentJob = { name: jobHeader[1], lines: [], runsOn: [] }
        jobBlocks.push(currentJob)
      }
      if (currentJob) {
        currentJob.lines.push(line)
        const runsOnMatch = line.match(/^\s*runs-on:\s*(.*?)\s*$/)
        if (runsOnMatch) {
          currentJob.runsOn.push({ lineNo: index + 1, value: runsOnMatch[1] })
        }
      }
    }
  })

  for (const job of jobBlocks) {
    const hasSecrets = SENSITIVE_SECRET_RE.test(
      job.lines.filter((line) => !/^\s*#/.test(line)).join('\n')
    )
    let allowed
    if (['tests.yml', 'common-ci-selftest.yml'].includes(file)) {
      if (hasSecrets) {
        allowed = isTemplate ? [TEMPLATE_ARC_RUNNER] : [ARC_ONLY_RUNNER, TEMPLATE_ARC_RUNNER]
      } else {
        allowed = isTemplate ? [TEMPLATE_TESTS_RUNNER] : [CI_COMUN_RUNNER, TEMPLATE_TESTS_RUNNER]
      }
    } else if (file === 'hygiene.yml') {
      allowed = [TEMPLATE_ARC_RUNNER]
    } else if (REUSABLE_TEST_WORKFLOWS.has(file)) {
      allowed = hasSecrets ? [ARC_ONLY_RUNNER] : [CI_COMUN_RUNNER]
    } else {
      allowed = [ARC_ONLY_RUNNER]
    }
    for (const entry of job.runsOn) {
      if (!allowed.includes(entry.value)) {
        fail(`${file}:${entry.lineNo} (${job.name}) runs-on must be ${allowed.join(' or ')} (got ${entry.value || 'a block'})`)
      }
    }
  }
}

if (errors.length > 0) {
  for (const error of errors) {
    console.error(`ERROR: ${error}`)
  }
  process.exit(1)
}

console.log('Template contract validation passed.')
