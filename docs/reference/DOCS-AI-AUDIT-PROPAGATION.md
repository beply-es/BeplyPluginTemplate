# Propagación de la auditoría IA de docs a los plugins

Estado de partida: 21-12-2026. Origen: la clave de BeplyProductoPack devuelve
`401 {"error":{"message":"User not found."}}` desde el 30-11 y nadie lo vio
hasta la release, porque v1.0–v1.4 salieron con la auditoría omitida.

## Contrato canónico (esta plantilla)

- `release.yml`: un único paso, sin `if:`, en el job `docs_release_audit` (solo en tag):

```yaml
      - name: Docs impact audit for immutable release tag
        env:
          BEPLY_DOCS_AI_API_KEY: ${{ secrets.BEPLY_DOCS_AI_API_KEY }}
          BEPLY_DOCS_AI_MODEL: ${{ secrets.BEPLY_DOCS_AI_MODEL }}
          BEPLY_DOCS_AI_PROVIDER: ${{ secrets.BEPLY_DOCS_AI_PROVIDER || 'openai' }}
          BEPLY_SKIP_DOCS_AI_AUDIT: ${{ vars.BEPLY_SKIP_DOCS_AI_AUDIT }}
        run: node scripts/ci/validate-docs-impact.mjs --require-ai
```

- Sin clave o sin modelo: falla cerrada. Solo `BEPLY_SKIP_DOCS_AI_AUDIT=true` (variable de repo) da la vía estática con aviso.
- 401/403: «credencial de la auditoría IA inválida o revocada: rotar BEPLY_DOCS_AI_API_KEY».
- Desaparece el input manual `skip_docs_ai_audit` de `workflow_dispatch`: omitir es una decisión del repo, visible y auditable, no de quien lanza el run. Vía urgente que lo sustituye: runbook en `docs/CI-CD.md` («Vía urgente: release sin auditoría IA»).
- `docs-ai-credential-probe.yml`: sonda semanal sin consumo de tokens; si falla, un job `alert` aparte (solo `issues: write`, sin checkout ni clave) abre la issue y distingue fallo de credencial de fallo del runner.

## Inventario (21-12-2026)

Regenerar con `python3 scripts/template/docs_ai_audit_inventory.py --org beply-es`.
«Clave» y «modelo» son la existencia del secreto de repo (nunca su valor), leída con `gh secret list`.

| Repo | Variante actual | Clave | Modelo | `BEPLY_SKIP_DOCS_AI_AUDIT` |
| --- | --- | --- | --- | --- |
| BeplyAmortizaciones | `input-only` | sí (desde 2026-11-20) | sí | — |
| BeplyAnticipos | `input-and-repo-var` | sí (desde 2026-11-20) | sí | — |
| BeplyAsientosPredefinidos | `static-off-tag` | no | no | — |
| BeplyBolsasHoras | `unconditional` | no | no | — |
| BeplyCalendar | `fallback-empty-key` | no | no | — |
| BeplyCartaPortes | `fallback-empty-key` | no | no | — |
| BeplyComisiones | `fallback-empty-key` | no | no | — |
| BeplyDataImport | `fallback-empty-key` | no | no | — |
| BeplyDocumentosRecurrentes | `input-only` | no | no | — |
| BeplyEmail | `shell-skip-var` | sí (desde 2026-11-20) | sí | — |
| BeplyExportInvoicesZIP | `fallback-empty-key` | no | no | — |
| BeplyFacturae | `static-off-tag` | no | no | — |
| BeplyGraphQL | `fallback-empty-key` | no | no | — |
| BeplyIntrastat | `input-only` | sí (desde 2026-11-20) | sí | — |
| BeplyInventarioValorado | `fallback-empty-key` | no | no | — |
| BeplyModelo130 | `fallback-empty-key` | no | no | — |
| BeplyModelo349 | `fallback-empty-key` | no | no | — |
| BeplyPluginTemplate | `unconditional` | no | no | — |
| BeplyPortal | `unconditional` | no | no | — |
| BeplyPrintChecker | `fallback-empty-key` | no | no | — |
| BeplyProductoPack | `input-and-repo-var` | sí (desde 2026-09-10) | sí | — |
| BeplyProyectos | `fallback-empty-key` | no | no | — |
| BeplyRemesas | `input-only` | sí (desde 2026-11-20) | sí | — |
| BeplyRutas | `unconditional` | no | no | — |
| BeplyServicios | `fallback-empty-key` | no | no | — |
| BeplySign | `static-off-tag` | no | no | — |
| BeplySwagger | `fallback-empty-key` | no | no | — |
| BeplyTPV | `input-only` | sí (desde 2026-07-27) | sí | — |
| BeplyTarifasAvanzadas | `fallback-empty-key` | no | no | — |
| BeplyTesoreria | `input-and-repo-var` | no | no | true |
| BeplyTrazabilidad | `input-only` | sí (desde 2026-08-04) | sí | — |

Variantes:

| Variante | Repos | Qué hace hoy | Riesgo |
| --- | --- | --- | --- |
| `fallback-empty-key` | 14 | Si la clave (o el modelo) está vacía, corre la estática con un aviso o sin él | Una release sale sin auditoría IA y nadie decide nada |
| `input-only` | 6 | Omite si quien lanza el run marca `skip_docs_ai_audit` | La omisión no queda como decisión del repo |
| `input-and-repo-var` | 3 | Omite con el input o con la variable de repo | Igual, más la vía buena |
| `static-off-tag` | 3 | Estática fuera de tag; IA obligatoria en tag | Ya falla cerrado, pero con un mensaje genérico ante 401 |
| `unconditional` | 4 | `--require-ai` sin condición | Ya falla cerrado; mensaje genérico (BolsasHoras: `BEPLY_DOCS_AI_API_KEY is required`) |
| `shell-skip-var` | 1 | La variable de repo evaluada en shell | Es la forma deseada, con otra sintaxis |

Solo 8 de los 31 repos tienen el secreto (y el de ProductoPack está revocado). Al propagar, 22 de los 23 restantes fallarán
cerrados en su próxima release salvo que antes tengan clave o la variable (BeplyTesoreria ya la tiene).

## Plan

**Fase 0 — Decisión de credencial (antes de tocar ningún repo, la toma el coordinador).**
Recomendado: un secreto de organización `BEPLY_DOCS_AI_API_KEY` (+ `_MODEL`, `_PROVIDER`)
con acceso a los repos seleccionados, para rotar en un solo sitio. Un secreto de repo
tiene prioridad sobre el de organización: hay que borrar los de repo caducados (empezando
por BeplyProductoPack) o la clave muerta seguirá tapando la buena. Los repos que no deban
tener auditoría IA reciben `BEPLY_SKIP_DOCS_AI_AUDIT=true` con su motivo en el board.
Lectura de vuelta: `Docs AI Credential Probe` por `workflow_dispatch` en verde en cada repo.

**Fase 1 — Release de la plantilla.** Fusionar esta PR, etiquetar la plantilla y
fijar ese SHA como `defaultRef` del sync.

**Fase 2 — Un PR por repo, por lotes de 5–6.** En cada repo:

1. `node scripts/template/sync-template.mjs --ref <tag>` (copia los módulos nuevos, la
   sonda y `tests.yml`, que ya ejecuta `test_docs_audit_credential.mjs`).
2. Sustituir en `release.yml` los pasos del job `docs_release_audit` posteriores a
   `setup-node` por el paso canónico. Quitar el input `skip_docs_ai_audit` y los pasos
   «Record skipped AI docs audit». Mantener checkout, `setup-node` y la cabecera del job.
3. El test `release workflow has one unconditional audit step…` del propio repo falla
   en rojo si el paso 2 no se ha hecho: el sync y la edición van en el mismo PR.
4. CI verde, revisión independiente, merge. Reejecutar el inventario: la fila pasa a `canonical`.

Orden: primero los que ya fallan cerrado (`unconditional`, `static-off-tag`, `shell-skip-var`:
8 repos, cambio sin efecto nuevo), después los que tienen clave, y al final los
`fallback-empty-key` sin clave, solo tras la Fase 0.

**Fase 3 — Hacerlo obligatorio.** Cuando el inventario dé 31/31 `canonical`, añadir a
`validate-release-model.mjs` la exigencia del paso canónico para que no reaparezcan variantes.

Reversión: revertir el PR del repo (vuelve su variante anterior); para una release urgente
sin clave, `BEPLY_SKIP_DOCS_AI_AUDIT=true` en el repo, y quitarla después.
