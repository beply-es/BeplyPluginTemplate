# Tools

Las capacidades IA del plugin siguen el contrato `beply.tools/v1`: una sola clase
`Lib/BeplyToolProvider.php` (`FacturaScripts\Plugins\<Plugin>\Lib\BeplyToolProvider`) que
BeplyChatAI (Bep y MCP) descubre por convención. Receta completa en la skill `beply-dev-fs`,
`references/08-tools-ia.md`.

## Canal antiguo retirado (BEP-4389)

`Lib/BeplyAgentToolProvider.php`, un `Tools/manifest.json` sin tools y su ejecutor
(`*ToolExecutor`, `*ToolsManifest`) son restos de la plantilla antigua. Donde ya existe
`Lib/BeplyToolProvider.php` se borran con:

```bash
python3 scripts/ci/plugin_hygiene.py legacy-tools --fix
```

El workflow `Hygiene` impide que vuelvan.

## Regla de seguridad

Si una tool escribe datos, el primer release debe ser `review_required`. Para pasar a autonomía
hace falta decisión explícita, tests y documentación del riesgo.
