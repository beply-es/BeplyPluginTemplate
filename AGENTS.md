# AGENTS.md

Guia obligatoria para agentes IA que trabajen sobre plugins Beply de FacturaScripts creados desde esta plantilla.

## Lectura inicial

1. `README.md`
2. `docs/CODEX-WORKFLOW.md`
3. `docs/TESTING.md`
4. `docs/FACTURASCRIPTS-STYLE-GUIDE.md`
5. `docs/DOCUMENTATION-GOVERNANCE.md`
6. `docs/AI-TOOLS-MANIFEST.md`
7. `docs/CI-CD.md`
8. `docs/TEMPLATE-SYNC.md`

Si el plugin es una reimplementacion visual de otro modulo, leer tambien `docs/ROM-COPY-CLEANROOM.md` antes de mirar nada del producto original.

## Reglas de trabajo

- Confirmar la matriz de FacturaScripts antes de desarrollar. La base esta en `.beply/facturascripts-matrix.json`.
- Por defecto se prueba `v2026.3` y `v2026.2` con PHP 8.2, el runtime de tenant (`php:8.2-fpm-alpine`); `min_php` no puede superarlo porque el backend rechaza la release (`PLUGIN_MIN_PHP_EXCEEDS_RUNTIME`). PHP 8.4 se escanea como compatibilidad, sin bloquear. Si sale una version nueva de FacturaScripts, anadirla al JSON y a CI antes de validar.
- No dar por terminado ningun cambio si falta test unitario, runtime o E2E de navegador para la funcionalidad afectada.
- Toda pantalla debe tener matriz de cobertura en `docs/testing/ui-coverage-matrix.json`. Si hay 50 botones visibles, los 50 deben estar cubiertos.
- Si el cambio modifica una ficha/listado/flujo de usuario, actualizar `docs/user/`, `docs/docs-sync/impact-map.json` y las referencias a documentacion base.
- Las vistas Twig deben extender el core o anadir deltas. No copiar plantillas completas del core salvo excepcion documentada.
- Las tools de IA siguen el contrato `beply.tools/v1` en `Lib/BeplyToolProvider.php` (skill `beply-dev-fs`, `08-tools-ia.md`). El canal antiguo (`Lib/BeplyAgentToolProvider.php`, `Tools/manifest.json` vacío y su ejecutor) está retirado: no se crea en plugins nuevos y `python3 scripts/ci/plugin_hygiene.py legacy-tools --fix` lo borra donde ya hay `BeplyToolProvider` (BEP-4389).
- Higiene común en CI (`.github/workflows/hygiene.yml`, `scripts/ci/plugin_hygiene.py`): cabecera de `DEUDA.md` calculada y filas con persona y plazo, sin ficheros que no son código ni nombres de cliente, dependencias fijadas en `.beply/dependencies.json`, sin `final` en `Lib/`, y `facturascripts.ini`, `CHANGELOG.md` y tag coincidentes (un solo decimal: FacturaScripts lee 14.10 como 14.1). Las excepciones llevan motivo en `.beply/hygiene.json`.
- Las mutaciones de IA empiezan en `review_required`. Cualquier accion peligrosa debe bloquear ejecucion autonoma.
- No pegar secretos en docs, tests, fixtures ni logs.
- Si sincronizas desde una version nueva de la plantilla, usa `scripts/template/sync-template.mjs`; no copies producto ni docs reales a mano.

## Cierre obligatorio

Antes de cerrar una tarea, dejar claro:

- matriz FacturaScripts probada;
- tests ejecutados;
- cobertura de controles actualizada;
- docs de usuario y docs base afectadas;
- tools IA anadidas o modificadas;
- pendientes que no se pudieron validar.
