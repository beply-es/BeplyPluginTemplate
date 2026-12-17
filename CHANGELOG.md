# Changelog

## v1.6 - 2026-12-16

- Suelo de cobertura: cuando el repositorio se llama como el plugin, la ruta del runner (`/_work/<Repo>/<Repo>/facturascripts/Plugins/<Repo>/`) dejaba todos los ficheros fuera del Clover (COV13 en todo el producto). Se toma la última aparición de la carpeta del plugin (BeplySGA, BEP-3988).

- CI común de tests y calidad de plugins (`reusable-plugin-quality.yml`, `reusable-plugin-e2e.yml`, `reusable-plugin-coexistence.yml`, `common-ci-selftest.yml`, aplicación con `scripts/template/apply_common_ci.py`): matriz obligatoria de 3 cores `v2025.71`, `v2026.72` y `v2026.8` (BEP-4357); E2E real sobre FacturaScripts con gate de inventario y resultados (BEP-4781); suelo de cobertura con `pcov` que solo puede subir (BEP-4786); detección de tests que solo leen código fuente sin contar como cobertura (BEP-4783); prohibición de siembra sin motivo y exigencia de usuario restringido en dinero/permisos (BEP-4784); convivencia entre parejas de plugins (BEP-4782); control común de traducciones en las 6 lenguas (BEP-4639).

- Higiene común en CI (workflow `Hygiene`, `scripts/ci/plugin_hygiene.py`, aplicación con `scripts/template/apply_hygiene.py`): cabecera de `DEUDA.md` calculada con vencidas por versión/fecha y filas con persona y plazo comprobable (BEP-4356); ficheros que no son código, tamaño, nombres de cliente desde el secreto `BEPLY_CLIENT_DENYLIST` y `export-ignore` (BEP-4358); dependencias fijadas, `.beply/dependencies.json` con motivo para versiones de desarrollo o mayores atrasadas y `dependabot.yml` (BEP-4359); sin `final` en `Lib/` y test `DinamicProxyContractTest` (BEP-4374); restos del canal de tools antiguo donde ya hay `BeplyToolProvider` (BEP-4389); `facturascripts.ini`, `CHANGELOG.md` y tag coincidentes, un solo decimal porque FacturaScripts lee 14.10 como 14.1 (BEP-4390).

- La release común falla si no publica (BEP-4785): la lectura de identidad del catálogo DEV ya no manda `releaseTrack` sin `sourceReleaseTag`/`sourceBranch` (el backend respondía 400 y ninguna versión llegaba a DEV, p. ej. BeplyCitas 2.53-2.55); el candidato comprueba ini, CHANGELOG y tag antes de publicar, y `scripts/ci/check_release_fails_closed.py` impide `exit 0` cuando falta un secreto en workflows de release propios.

- El ZIP del plugin ya no lleva `DEUDA.md` (en cualquier carpeta) ni la carpeta raíz `landing/`: siguen en Git por contrato de la skill de plugins, pero contienen deuda con responsables y precios, y no son del cliente. Nombre exacto y sensible a mayúsculas (`deuda.md`, `DEUDA.md.bak`, `Landing/` o `landing2/` sí entran); `landing` solo en la raíz. Afecta a cada plugin cuando suba su `contract_sha` (TAREA-812, BricoDepotIntegration 1.1).

- El contrato CI comprueba el mismo SHA fijado para release y promocion en los plugins.

- Exigir el proveedor de tools desde la primera tool, pack o runtime tool; los plugins sin tools solo necesitan el manifiesto.

- La CI y los validadores leen los cores de la matriz propia de cada plugin; los impactos `in_preparation` pueden carecer de URL publicada hasta la release.

## v1.5 - 2026-10-08

- El candidato DEV solo sale en verde si lee de vuelta del catalogo DEV
  exactamente una fila `pending_review` para los bytes subidos y el
  `pluginId`/`versionId` devueltos. Un plugin que el catalogo DEV no conoce se
  rechaza antes de subir nada (su alta va por la ingesta canonica de k3s): su
  primera subida crearia una submission y fallaria despues, sin reintento posible.
- El candidato inmutable sube un portador `beply-plugin-source-provenance-v1`
  (job interno `source_provenance`) y el POST a DEV, en un job separado con
  `needs`, envia el localizador `sourceProvenance` y
  `sourceProvenanceEnvironment`. El tag debe pelar exactamente al commit del run.
- Anade el contrato reutilizable build-once para publicar un unico asset
  inmutable en DEV y promover exactamente los mismos bytes a PROD tras DEV100.
- Define evidencia machine-readable fail-closed para UUID/versionId, SHA-256,
  bytes, tag y source SHA.
- Convierte los workflows del template en adapters finos y evita que el sync
  sobrescriba adapters de release existentes durante la migracion de plugins.
- `min_php` vuelve a 8.2, el runtime de tenant (`php:8.2-fpm-alpine`): con 8.4 el
  backend rechaza toda release (`PLUGIN_MIN_PHP_EXCEEDS_RUNTIME`) y los plugins
  creados desde la plantilla lo heredaban. La CI prueba en 8.2 y el escaneo PHP 8.4
  queda como compatibilidad que no bloquea. El contrato exige `min_php` <= 8.2.

## v1.4 - 2026-06-17

- Anade contratos de plantilla para desarrollo Codex, testing multiversion,
  documentacion, clean-room ROM copy y tools IA.
- Anade lock de plantilla y sync controlado de tooling comun para plugins ya
  creados sin pisar producto.
- Actualiza la matriz objetivo a FacturaScripts v2026.3/v2026.2 con PHP 8.4.
- Refuerza CI/CD con validadores de contrato, docs impact, release model y
  auditoria IA de documentacion en tags.

## v1.3 - 2026-06-08

- Adds a GitHub-hosted fallback for the PHP 8.4 compatibility job when `BEPLY_GHA_RUNNER` is not available for the repository.
- Supersedes the cancelled `v1.2` validation run without moving the existing immutable tag.

## v1.2 - 2026-06-08

- Skips browser E2E jobs on tag validation runs to keep PHP 8.4 releases focused on scanner, unit, and runtime gates.
- Declara `min_php = 8.4` para la release de compatibilidad PHP 8.4.
- Anade un gate CI dedicado con scanner de compatibilidad PHP 8.4.
- Ajusta Composer/validadores para ejecutar la suite sobre plataforma PHP 8.4.
