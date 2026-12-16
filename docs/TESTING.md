# Testing obligatorio

La plantilla no acepta "smokes" como cobertura final. El smoke inicial solo demuestra que el scaffolding arranca.

## Capas

| Capa | Objetivo | Requisito |
| --- | --- | --- |
| Unit | Reglas puras, contratos, normalizadores, policies | Obligatorio |
| Runtime | Modelos, tablas, Init, extensiones FacturaScripts | Obligatorio |
| E2E | Flujo real en navegador con datos seed | Obligatorio |
| Visual | ROM copy, pantallas complejas, regresion UI | Obligatorio cuando hay UI relevante |
| Docs | Impacto usuario/base y auditoria IA | Obligatorio |
| Tools IA | Manifest, schema, executor y seguridad | Obligatorio si hay tools |

## Cobertura de interfaz

Cada pantalla se declara en `docs/testing/ui-coverage-matrix.json`.

Para cada control visible:

- `id`: estable, namespaced por pantalla.
- `label`: texto visible.
- `type`: button, link, field, filter, tab, menu, modal, row-action, bulk-action, state.
- `surface`: controller, route o template.
- `preconditions`: datos que hay que crear.
- `testIds`: specs que lo cubren.
- `cleanup`: como se deja el entorno limpio.

Si hay 50 botones, hay 50 entradas y 50 pruebas. Las pruebas deben crear datos, ejecutar la accion, verificar resultado y limpiar.

## Datos de prueba

- Los seed viven en `Test/E2E`, `tests/fixtures` o scripts equivalentes.
- Cada spec debe poder ejecutarse en una base limpia.
- Los datos deben llevar prefijo claro, por ejemplo `E2E_BeplyPluginTemplate_`.
- La limpieza se ejecuta aunque el test falle cuando sea posible.

### Prohibido sembrar por codigo lo que hace la UI (BEP-4784)

Un test que prepara a mano lo que en produccion no se puede hacer pasa en verde y el fallo llega al
cliente (Modelo 115: las retenciones no se podian configurar desde la pantalla y el E2E las
sembraba por PHP). Reglas, comprobadas por `scripts/ci/check_tests_quality.py` en el CI comun:

- **TST12** En un spec E2E, lo que hace la UI se hace por la UI: crear, editar, configurar, cambiar
  estado o permisos. Solo se siembran precondiciones que no son el flujo probado (empresa, cliente
  de partida) y cada siembra (`execSync('php ...')`, SQL directo, `request.post('/api/...')`) lleva
  encima `// beply-seed: <motivo>`. Sin motivo, el CI falla.
- **TST13** Nada de usuarios o bases de datos simulados para probar permisos o dinero
  (`stdClass` con `admin`, `createMock(User::class)`, `->admin = true`, base falsa): el CI avisa.
- **TST14** Cada flujo de dinero o de permisos se marca en `docs/testing/ui-coverage-matrix.json`
  con `"critical": "money"` o `"critical": "permissions"` y necesita al menos un test runtime con
  base real y usuario restringido en `runtimeTestIds` (un `Test/...php` con `@group restricted-user`).
  Sin el, el CI falla. **TST15** avisa si la matriz no marca ningun control critico.

```ts
test('el gestor configura la retencion y la factura la aplica', async ({ page }) => {
    // beply-seed: cliente de partida; el flujo probado es la configuracion y la factura
    execSync('php Tests/seed-customer.php E2E_Modelo115_cliente');
    await page.goto(`${BASE_URL}/EditSettings?activetab=EditModelo115`);   // por la UI
    ...
});
```

### Tests que leen el codigo no cuentan como cobertura (BEP-4783)

Un test que abre `Controller/`, `Model/`, `Lib/`, `View/`, `XMLView/`, `Assets/`, `Init.php`... y busca
texto no prueba que el programa funcione. **TST10**: el CI falla si un test asi no esta declarado como
contrato estatico (`@group static-contract` en PHPUnit, `// beply-static-contract: <motivo>` en JS).
Declarado, sigue ejecutandose, pero la cobertura se mide con `--exclude-group static-contract` y
**TST11** impide citarlo como evidencia en la matriz UI. Al tocar el plugin se sustituye por un test
que ejecute el codigo. Leer `Translation/`, `facturascripts.ini`, `Tools/manifest.json` o `docs/` si
vale (son datos, no codigo).

## Multiversion FacturaScripts

La matriz canonica vive en `.beply/facturascripts-matrix.json`. `tests.yml` y los validadores la leen; cada plugin cambia sus cores editando solo ese fichero. CI ejecuta contra cada `supported[].ref` marcado como `required`.

Politica comun (BEP-4357, `scripts/ci/facturascripts_matrix_policy.py`): **v2025.71** (PROD de
Beply), **v2026.72** (ultima estable) y **v2026.8** son obligatorios, ninguno en `canary` ni con
`required: false`, ni en el JSON ni en matrices fijas de `.github/workflows/*.yml`. El CI comun
falla si alguien los rebaja. `--fix` lo corrige.

Cuando salga una version nueva:

1. Cambiar la politica en `facturascripts_matrix_policy.py` (un solo sitio para todos).
2. Ejecutar `scripts/template/apply_common_ci.py` en cada plugin (o `--fix` de la politica).
3. Ejecutar toda la matriz.
4. Documentar incompatibilidades en `CHANGELOG.md` y `README.md`.

## Criterio de cierre

Un cambio solo esta terminado si:

- unit/runtime/E2E pasan;
- la matriz UI cubre controles nuevos o modificados;
- las docs de usuario y base estan actualizadas;
- las capturas/evidencias necesarias estan versionadas o enlazadas;
- no quedan skips silenciosos en CI;
- el CI comun (`.github/workflows/beply-common-ci.yml`) esta en verde: traducciones, calidad de
  tests, suelo de cobertura, E2E en los tres cores y convivencia.
