# CI/CD Beply

## Modelo build-once

Por defecto el ZIP excluye `scripts/`. Un plugin que necesita directorios de
runtime puede declararlos en `.beply/package-policy.json`, por ejemplo
`{"schema":1,"includeScripts":["runtime"]}`. Solo se incorporan los
subdirectorios declarados; siguen excluidos los archivos prohibidos y los
enlaces simbólicos. La ausencia de política conserva la exclusión completa.

- `main` y pull requests solo validan; no publican candidatos.
- Un tag inmutable `vX.Y`, coincidente con `facturascripts.ini version`, construye un unico ZIP determinista.
- Ese ZIP se publica como asset del GitHub Release y los mismos bytes se suben a DEV `pending_review`.
- Una reejecucion descarga el asset existente; no reconstruye.
- PROD solo acepta el mismo tag, source SHA, SHA-256 y numero de bytes que superaron DEV100.
- La promocion descarga el asset existente; nunca ejecuta el builder.
- Si el repositorio fue renombrado después de publicar un tag histórico, el caller puede declarar la procedencia histórica exacta (`source_repo_full_name`, URL y fecha de publicación). Los overrides de repo y URL viajan juntos, el asset se descarga desde esa identidad y los bytes/checksum/tag/source SHA siguen siendo inmutables.

## Secrets

| Secret | Uso |
| --- | --- |
| `BEPLY_DEV_CI_TOKEN` | Subida de candidato dev |
| `BEPLY_PROMOTION_GITHUB_TOKEN` | Lectura del run/log DEV100 exacto |
| `BEPLY_PROD_CI_TOKEN` | Subida del mismo asset a PROD |
| `BEPLY_DEV_PLUGIN_ARTIFACT_SIGNING_PRIVATE_KEY` | Firma DEV opcional; si se declara, requiere key ID |
| `BEPLY_DEV_PLUGIN_ARTIFACT_SIGNATURE_KEY_ID` | Identidad de clave DEV opcional |
| `BEPLY_PLUGIN_ARTIFACT_SIGNING_PRIVATE_KEY` | Firma PROD opcional; si se declara, requiere key ID |
| `BEPLY_PLUGIN_ARTIFACT_SIGNATURE_KEY_ID` | Identidad de clave PROD opcional |
| `CODECOV_TOKEN` | Cobertura, opcional |
| `BEPLY_DOCS_AI_API_KEY` | Auditoria IA de docs en tags |
| `BEPLY_DOCS_AI_MODEL` | Modelo de auditoria IA |
| `BEPLY_DOCS_AI_PROVIDER` | Proveedor: `openai` (por defecto), `openrouter` o `gemini` |
| `BEPLY_DOCS_REPO_PATH` | Sync local de docs |

La descarga del asset y la lectura de `published_at` usan `github.token` para
la misma identidad `source_repo_full_name`. `BEPLY_PROMOTION_GITHUB_TOKEN` se
reserva para el run/log DEV100, que puede estar en otro repositorio privado.
No se presupone que ese token de evidencia tenga acceso al repositorio del
plugin. Los permisos existentes no se amplían para completar la promoción.

Variables recomendadas:

| Variable | Uso |
| --- | --- |
| `BEPLY_GHA_RUNNER` | Solo `arc-runner-prio` cambia algo: manda los jobs al conjunto prioritario de ARC. Cualquier otro valor, o ninguno, deja `arc-runner-set` |
| `BEPLY_SKIP_DOCS_AI_AUDIT` | Solo el valor exacto `true` omite la auditoría IA de docs en la release: corre la estática y deja un aviso. Es una decisión explícita del repo, no un respaldo |

Ningún job corre en runners hospedados de GitHub (TAREA-371: sin presupuesto de
Actions). Todo `runs-on` es `${{ vars.BEPLY_GHA_RUNNER == 'arc-runner-prio' &&
'arc-runner-prio' || 'arc-runner-set' }}`, que solo puede dar ARC: una variable
puesta a `ubuntu-latest` no saca los jobs de ARC. La única excepción es `tests.yml`
en la propia plantilla pública, que conserva su CI hospedada gratuita comparando
`github.repository`; en cualquier copia esa rama nunca se cumple.
`validate-template-contract.mjs` rechaza cualquier otra forma.
La prueba `test_reusable_runners.py` descubre los workflows con `workflow_call`
independientemente de su nombre o extensión YAML y exige el selector ARC
cerrado en cada job. Falla ante claves duplicadas, alias o reusables anidados
sin revisar; un plugin que solo llama workflows remotos no necesita copiarlos.

## Dependencias de CI (`.beply/ci-dependencies.json`)

Si los tests del plugin necesitan otros plugins de Beply (por ejemplo, un SAT que usa Proyectos y
StockAvanzado), se declaran en `.beply/ci-dependencies.json`. El fichero es del plugin: la
sincronización nunca lo crea ni lo sobrescribe. Sin él, o con `plugins` vacío, la CI es la de
siempre: los huecos de checkout se saltan y el runtime recibe solo el plugin.

```json
{
  "schema": 1,
  "plugins": [
    {
      "repository": "beply-es/BeplyProyectos",
      "ref": "<commit de 40 hex>",
      "folder": "BeplyProyectos",
      "sshKeySecret": "BEPLY_PROYECTOS_READ_KEY"
    }
  ]
}
```

- `repository`: solo `beply-es/<repo>`, distinto del propio plugin.
- `ref`: un commit exacto. No valen ramas ni tags, para que la CI no cambie sin un commit del plugin.
- `folder`: el nombre de la carpeta en `Plugins/`, que es el `name` del `facturascripts.ini` de la
  dependencia.
- `sshKeySecret`: el **nombre** del secreto de Actions con la deploy key de solo lectura de ese
  repositorio. Tiene que seguir el patrón `BEPLY_<REPO>_READ_KEY`. El valor nunca va en el fichero.
  GitHub lo enmascara en los logs y el checkout no lo deja guardado (`persist-credentials: false`).
- Como mucho 4 dependencias.

Antes de clonar, cada job pesado comprueba que exista cada secreto nombrado. Ese paso solo recibe
el nombre y un `true`/`false` (`secrets[…] != ''`), nunca el valor. Si falta alguno, el job queda en
rojo con «Falta el secreto X»: nunca hace un checkout anónimo ni se salta la dependencia.

`scripts/ci/read-ci-dependencies.mjs` valida la lista en Quality Contract. Si es inválida, Quality
Contract falla y ningún job pesado arranca. Unit, Runtime y E2E clonan cada dependencia junto al
plugin. Runtime y E2E pasan `CI_PLUGIN_FOLDERS=<plugin>,<deps>` y `CI_PLUGIN_DEPENDENCIES=<deps>` a
`setup-runtime.php`. Con dependencias, `setup-runtime.php` prepara el core y la empresa antes de
activar los plugins, y crea las tablas de todos en varias pasadas, porque unas apuntan a las de
otro plugin. Sin dependencias, la secuencia no cambia. `test_ci_dependencies.mjs` y
`test_ci_dependencies_workflow.py` fijan ambas cosas.

El servidor de E2E (`php -S`) usa el mismo PHP que el runtime de tenant: el JIT apagado
(`opcache.jit_buffer_size=0`) y `memory_limit=256M`. setup-php enciende el JIT, y PHP 8.2 en arm64
da segfault con él al servir BeplyServicios. En el runtime de tenant el JIT no está activo, así que
apagarlo en CI no esconde nada: alinea la CI con PROD. Si el servidor cae, el job imprime su estado
de salida y el final de su log.

El resto de la preparación propia del plugin no necesita la plantilla:

- **Clases comunes de los tests runtime.** El `bootstrap` de `phpunit.runtime.xml.dist` (que no se
  sincroniza) apunta a un fichero del plugin en `Test/`, que carga `.github/ci/runtime-bootstrap.php`
  y después sus clases.
- **Datos fijos de E2E.** Van en `globalSetup` y `globalTeardown` de Playwright, dentro de `tests/`.

## Gates

`Tests` valida:

- contrato de plantilla;
- matriz FacturaScripts;
- PHP 8.2, el runtime de tenant, en lint, unit, runtime y E2E (`min_php` nunca lo supera);
- compatibilidad PHP 8.4 como aviso que no bloquea;
- lint;
- unit;
- runtime;
- E2E;
- docs impact static audit.

`Release Plugin` valida:

- workflow `Tests` terminado en verde;
- docs audit IA obligatoria en tag (ver «Credencial de la auditoría IA de docs»);
- tag/version coherente;
- SHA exacto del contrato reutilizable;
- un unico build o reutilizacion del release existente;
- checksum, bytes, UUID y estado `pending_review` de DEV;
- lectura de vuelta, en el mismo paso que la subida, de exactamente una fila
  `pending-releases` de DEV con el repo, tag, slug, version, SHA-256 y bytes
  enviados y el `pluginId`/`versionId` devueltos. La respuesta del POST no
  prueba la fila;
- antes de subir nada, que el plugin ya exista en el catalogo DEV: su release
  anterior `vX.Y` tiene que responder en `release-witness`. Un plugin nuevo
  (sin release anterior o sin esa version en DEV) falla cerrado sin POST: su
  alta va por la ingesta canonica de k3s (`dev/prod-plugin-artifact-ingest.yml`).
  Cualquier otra respuesta del catalogo es un error de lectura, nunca "nuevo".

`Promote Immutable Plugin To PROD` exige:

- confirmacion literal del efecto;
- run DEV terminal `success`, workflow/event/head SHA exactos;
- exactamente un registro `BEPLY_PLUGIN_DEV100_EVIDENCE_JSON`;
- `versionId`, SHA-256, bytes, tag y source SHA iguales a los esperados;
- descarga del asset del GitHub Release, sin rebuild;
- candidato PROD `pending_review` con evidencia machine-readable.

El registro DEV100 canonico contiene solo identidad tecnica no sensible:

```json
{"schemaVersion":"beply.plugin.dev100.v1","pluginName":"PluginName","version":"1.2","versionId":"11111111-1111-4111-8111-111111111111","checksum":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","fileSize":4242,"releaseTag":"v1.2","sourceSha":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
```

Campos extra, registros duplicados, UUID no canonico, `latest`, SHA abreviado o bytes no positivos fallan cerrados.
El productor debe ensamblar el nombre del marcador en runtime para que la línea
de código que Actions imprime no simule un segundo registro.

Por defecto, la promocion conserva el contrato de un solo registro global. Un
Full-Set que valide varios plugins puede activar `allow_other_plugin_evidence`:
el parser valida de forma canonica todos los registros, exige exactamente uno
para el `pluginName` promovido y rechaza peers invalidos o duplicados del
objetivo. El opt-in no relaja la identidad inmutable ni permite seleccionar por
`latest`, version parcial o posicion en el log.

## Procedencia de fuente (`beply-plugin-source-provenance-v1`)

El candidato inmutable se divide en dos jobs:

1. `source_provenance` (`Publish Immutable Release And Source Provenance Carrier`):
   comprueba que `refs/tags/${GITHUB_REF_NAME}^{commit}` es exactamente
   `GITHUB_SHA`; las publicaciones nuevas requieren un tag ligero y rechazan
   tags anotados antes de publicar. Un dispatch de procedencia sobre una release
   historica conserva el pelado del tag anotado, sin reetiquetarlo. Construye o reutiliza el
   asset del GitHub Release, genera el manifiesto con
   `scripts/ci/build_source_provenance_manifest.mjs` y lo sube como unico fichero
   `plugin-source-provenance.json` en el artefacto
   `plugin-source-provenance-${{ github.run_id }}-${{ github.run_attempt }}`
   con `actions/upload-artifact@<sha40>` (paso `Upload plugin source provenance carrier`).
2. `publish` (`needs: source_provenance`): descarga los mismos bytes, comprueba
   SHA-256 y tamano, y hace el POST con
   `sourceProvenance={"runId","runAttempt","publisherJobId","manifestArtifactId"}`,
   `sourceProvenanceEnvironment` (`dev` por defecto), `releaseTrack` explicito y
   `sourceBranch` igual al tag.

El manifiesto es JSON canonico (claves ordenadas, sin espacios ni salto final) y
replica el esquema estricto del backend. Contiene repositorio e id, commit, tag,
workflow llamador y su blob en ese commit, run/attempt, `publisherJobKey` (clave
del job llamador, `caller_job_key`), id del job interno, evento y ref; release id
y `published_at`; asset id, nombre, `digest` de la API y bytes; y `fsName`/version.

El ZIP se construye siempre una sola vez, de forma determinista, y el asset
publicado (nuevo o reutilizado) se descarga y se compara byte a byte con esa
construccion antes de firmar el manifiesto. Un asset subido a mano o
pre-colocado falla cerrado.

Modo «solo procedencia»: un `workflow_dispatch` sobre el ref del tag ya
publicado no crea ninguna release y exige que exista; reconstruye, compara byte a
byte con el asset publicado, genera el portador con `event=workflow_dispatch` y
hace POST del mismo asset para mejorar el testigo de la version existente. Para
usarlo, el `release.yml` del plugin **en el commit del tag** tiene que declarar
`workflow_dispatch` y llamar ya a este reusable, y la raiz tiene que incluir
`workflow_dispatch` en `events`. Los tags anteriores a este contrato no se
pueden rellenar asi. Ademas, la plataforma exige hoy que el asset lo haya
subido `github-actions[bot]` durante el propio run (`created_at >= run.created_at`).
Por eso, un dispatch sobre una release publicada antes de ese run falla cerrado
hasta que se decida otra cosa.

Como el POST sale del mismo run, la plataforma registra el testigo como
`pending` (el job publicador ya esta `completed/success`, el run no). Cuando el
run termina en `success`, la plataforma lo reverifica y lo pasa a `verified`.

La plataforma lo acepta solo con una raiz `tag-publisher` que permita el SHA
exacto de este reusable. Ademas, en el `release.yml` del plugin,
`with.contract_sha` tiene que ser literalmente ese mismo SHA: el tooling (ZIP y
manifiesto) se descarga de `contract_sha`, y una expresion u otro commit se
rechazan. Si no la tiene, rechaza la subida: primero se configura
la raiz y despues se sube el pin del plugin. Un `uses:` local (el propio
template) nunca cumple esa raiz, asi que `release.yml` del template pasa
`submit_source_provenance: false`. Si hace falta reintentar, se relanzan todos
los jobs: relanzar solo el POST cambia el attempt y la plataforma lo rechaza.

## Plataforma

La API de release es:

```text
POST /api/v1/plugins/release
```

El ZIP debe incluir `facturascripts.ini` y version coherente. La plataforma deja cada candidato en `pending_review` hasta aprobacion canonica. Un upload, GitHub Release, attestation o R2 verde no sustituye la validacion funcional DEV/PROD.

## Consumo desde un plugin

El plugin conserva adapters finos y fija el contrato revisado por SHA completo.

Para la puerta previa de verificación de tag inmutable (`verify_tests`), el plugin invoca el workflow reutilizable `reusable-release-tag-gate.yml` fijado por SHA (sin `actions/checkout`, sin caché, con permisos mínimos `actions: read` y `contents: read`):

```yaml
jobs:
  verify_tests:
    name: Verify Tests Workflow
    uses: beply-es/BeplyPluginTemplate/.github/workflows/reusable-release-tag-gate.yml@0123456789abcdef0123456789abcdef01234567
    with:
      expected_repo: beply-es/MiPlugin
      expected_jobs: '["guardrails","unit","e2e"]'
```

Esta puerta rechaza cualquier ref que no sea tag (`github.ref_type != 'tag'` o `github.ref != refs/tags/<tag>`), comprueba que `refs/tags/<tag>` pela exactamente a `github.sha`, falla cerrado si existe una rama homónima `refs/heads/<tag>` o si la consulta devuelve un error HTTP distinto de `404` (`500`/`403`) o un payload inesperado en HTTP `200`, y exige un run verde más reciente de `Tests` disparado por `push` del tag con exactamente todos los `expected_jobs` en `completed/success`. Para recuperar un fallo de `Tests` sobre un tag existente se relanza el run de `push` del tag (nunca un `workflow_dispatch` de `Tests`).

`scripts/ci/release_tag_gate_contract.py` (requiere `PyYAML==6.0.2`) valida que `expected_jobs` y `optional_jobs` casan exactamente con los nombres reales de job expandidos de `tests.yml` (incluyendo `strategy.matrix` con `include`/`exclude` y el sufijo ` (vals)` de GitHub Actions). Cada repositorio consumidor puede ejecutarlo en su CI (job `guardrails` o `quality_contract`), importando `validate_consumer_release_tag_gate(...)` o directamente por CLI:

```bash
python3 scripts/ci/release_tag_gate_contract.py \
  --release .github/workflows/release.yml \
  --tests .github/workflows/tests.yml \
  --expected-repo beply-es/MiPlugin \
  --matrix .beply/facturascripts-matrix.json  # opcional si tests.yml usa fs_refs
```

Para la publicación del candidato inmutable:

```yaml
jobs:
  publish:
    uses: beply-es/BeplyPluginTemplate/.github/workflows/reusable-immutable-plugin-candidate.yml@0123456789abcdef0123456789abcdef01234567
    with:
      contract_sha: 0123456789abcdef0123456789abcdef01234567
```

La promocion usa el workflow reutilizable equivalente con el mismo SHA. El
plugin fija ambos workflows a ese mismo SHA de 40 caracteres y lo pasa como
`contract_sha`; la plantilla se llama a si misma en local. El
template es publico y no requiere un secreto de checkout; los tokens de
catalogo y de lectura de evidencia privada siguen siendo obligatorios y
fail-closed. No se copia packaging, transporte, parsing de evidencia ni logica
de promocion al repositorio consumidor. Las validaciones inevitables del
producto permanecen en su adapter y su E2E.

## CI común de todos los plugins (Ola 0, auditoría BEP-3988)

Tres workflows reutilizables, llamados por SHA desde `.github/workflows/beply-common-ci.yml` del
plugin (lo genera `scripts/template/apply_common_ci.py`; no se edita a mano). Corre en push a
`main`, tags `v*`, PR y cada noche (`schedule`). Los scripts salen de la plantilla en el mismo SHA
(`template_ref`); el job `prepare` falla si el `@` del `uses:` y `template_ref` no coinciden.

| Workflow | Jobs | Tarjeta | Qué exige |
| --- | --- | --- | --- |
| `reusable-plugin-quality.yml` | `Core matrix policy` | BEP-4357 | v2025.71, v2026.72 y v2026.8 obligatorios en la matriz JSON y en cualquier matriz fija |
| | `Translations` | BEP-4639 | `check_i18n.py`: 6 lenguas con paridad, claves inexistentes contra plugin + dependencias + core 2025.71, literales sin clave (XMLView, getPageData, addView/addFilter/addButton, Tools::log, Twig, JS), idiomas extra a medias; aviso de copias del castellano |
| | `Tests quality` | BEP-4783, BEP-4784 | `check_tests_quality.py`: TST10-TST15 (ver `docs/TESTING.md`) |
| | `Coverage floor` | BEP-4786 | PHPUnit unit + runtime con pcov en el core de PROD, sin `static-contract`; `coverage_floor.py` contra `.beply/coverage-floor.json`, que solo puede subir (se compara con la rama base) |
| `reusable-plugin-e2e.yml` | `E2E FS <core>` × 3 | BEP-4781 | FacturaScripts real en cada core de la política y todas las specs de `tests/e2e`; `e2e_result_gate.py`: ningún spec fuera de la config salvo `.beply/e2e-excluded.json` con motivo, ningún fallo, ningún saltado, al menos un test |
| `reusable-plugin-coexistence.yml` | `Coexistence with <socio>` | BEP-4782 | Por cada socio de `.beply/coexistence.json`: `coexistence_scan.py` (controladores, modelos, tablas y vistas que se pisan; aceptados solo con `resolution`) y las suites runtime de los dos con los dos activos |

Piezas compartidas: `.github/actions/fs-runtime` (PHP, composer, PostgreSQL, `config.php` y
`setup-runtime.php`) y `.github/actions/ci-dependencies` (clona hasta 4 plugins con su deploy key).
Necesitan `secrets: inherit` en el `uses:` para las deploy keys de dependencias y socios.

Aplicar o actualizar en un plugin (local; revisar el diff y commitear en su rama):

```bash
python3 scripts/template/apply_common_ci.py --plugin /ruta/Plugin \
  --core-translations /ruta/facturascripts-2025.71/Core/Translation \
  [--coverage-floor <medido>] [--mark-static-contracts] [--partner Carpeta=beply-es/Repo]
```

`--mark-static-contracts` marca los tests TST10 como contrato estático: siguen corriendo, dejan de
contar como cobertura y no valen para la matriz; se sustituyen al trabajar el plugin. El gate de
release (`reusable-release-tag-gate.yml`) mira solo `tests.yml`: el CI común se exige con la
protección de rama hasta que el gate acepte otros workflows.

## Credencial de la auditoría IA de docs

La release ejecuta un único paso, sin condiciones:
`node scripts/ci/validate-docs-impact.mjs --require-ai`. La decisión vive en
`scripts/ci/docs-audit-credential.mjs`:

| Situación | Resultado |
| --- | --- |
| Variable de repo `BEPLY_SKIP_DOCS_AI_AUDIT=true` | Auditoría estática y aviso `::warning::`; la release sigue |
| Falta `BEPLY_DOCS_AI_API_KEY` o `BEPLY_DOCS_AI_MODEL` | La release falla cerrada con el nombre del secreto que falta |
| El proveedor responde 401 o 403 (o 400 `API_KEY_INVALID` en Gemini) | Falla con «credencial de la auditoría IA inválida o revocada: rotar BEPLY_DOCS_AI_API_KEY» |
| Otro error del proveedor (429, 5xx…) | Falla como error del proveedor, nunca como credencial |
| El modelo devuelve `passed: false` | Falla como hallazgo de contenido (`AI docs audit failed`) |

Ningún mensaje repite la clave: el cuerpo de error del proveedor se recorta y se
redacta antes de imprimirlo.

`Docs AI Credential Probe` (`.github/workflows/docs-ai-credential-probe.yml`)
corre cada lunes y bajo demanda. Hace una sola llamada GET autenticada que no
consume tokens (`/v1/models/<modelo>` en OpenAI, `/api/v1/key` en OpenRouter,
`/v1beta/models/<modelo>` en Gemini, con la clave en la cabecera
`x-goog-api-key` y nunca como `key=` en la URL).

Si falla en la ejecución programada, un job aparte (`alert`, con `needs: probe`)
abre o actualiza la issue «Auditoría IA de docs: la credencial no pasa la
comprobación semanal». Solo ese job tiene `issues: write`, y no hace checkout ni
recibe la clave; el job `probe`, que sí la recibe, solo tiene `contents: read`.
La issue distingue dos causas con la salida `probe_outcome` del job `probe`:
la sonda se ejecutó y rechazó la credencial o la configuración, o el job falló
antes (runner, checkout o `setup-node`) y la credencial no llegó a comprobarse.

Para rotar la clave:

1. Genera una clave nueva en el proveedor configurado en `BEPLY_DOCS_AI_PROVIDER`.
2. Guárdala sin imprimirla: `gh secret set BEPLY_DOCS_AI_API_KEY -R beply-es/<Plugin>`
   (pide el valor por la entrada estándar).
3. Lanza `Docs AI Credential Probe` con `workflow_dispatch` y comprueba que
   termina en verde.
4. Revoca la clave antigua en el proveedor y cierra la issue de aviso si la había.
5. Repite la release (nuevo intento del mismo tag) solo cuando la sonda esté en verde.

### Vía urgente: release sin auditoría IA

Sustituye al antiguo input manual del workflow, que ya no existe. Úsala solo si
hay que publicar una release antes de poder rotar la clave, con la decisión
registrada. Necesita permisos de **admin** en el repo del plugin.

> Mientras la variable exista afecta a **todos** los runs del repo: cualquier
> release (de cualquier tag) sale sin auditoría IA, y la sonda semanal termina en
> verde con un aviso, sin comprobar la clave ni abrir la issue. Bórrala en cuanto
> termine la release.

1. Registra antes el uso en `coordinacion/tools-chief/COLA-MERGES.md` y en la
   tarjeta del board: repo, tag, motivo, quién lo decide y hora de alta.
2. Activa la omisión:
   `gh variable set BEPLY_SKIP_DOCS_AI_AUDIT --body true -R beply-es/<Plugin>`.
3. Relanza solo los jobs fallidos del run del tag, sin crear un tag nuevo:
   `gh run list -R beply-es/<Plugin> --workflow release.yml --branch <tag> -L 1`
   para obtener el `<run-id>`, y después
   `gh run rerun <run-id> --failed -R beply-es/<Plugin>`. En el log del job de
   la auditoría debe salir el aviso «Auditoría IA de docs omitida».
4. Al terminar el run, bórrala:
   `gh variable delete BEPLY_SKIP_DOCS_AI_AUDIT -R beply-es/<Plugin>`.
5. Comprueba que ya no está:
   `gh variable list -R beply-es/<Plugin> | grep -c BEPLY_SKIP_DOCS_AI_AUDIT`
   tiene que dar `0`.
6. Anota en COLA-MERGES y en el board la hora de baja y el resultado de la
   comprobación del paso 5. La rotación de la clave sigue pendiente hasta que la
   sonda esté en verde.
