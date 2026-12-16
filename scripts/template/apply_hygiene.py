#!/usr/bin/env python3
"""Aplica la higiene común de la Ola 0 a un plugin (BEP-4356, 4358, 4359, 4374, 4389, 4390, 4785).

Uso (desde un worktree del plugin, nunca sobre el checkout compartido):

    python3 <plantilla>/scripts/template/apply_hygiene.py --template <plantilla> --plugin <worktree-del-plugin>

Pasos, todos deterministas e idempotentes:

1. Copia los checks comunes de la plantilla (workflow Hygiene y scripts).
2. Crea lo que falte: .github/dependabot.yml según los ecosistemas que use el plugin,
   .beply/dependencies.json vacío y .beply/hygiene.json (personas y desde qué tag se exige
   el CHANGELOG: la versión más antigua que ya tiene sección, sin ocultar huecos posteriores).
3. Arreglos automáticos: quita «final» de Lib/, añade export-ignore, recalcula la cabecera de
   DEUDA.md y concreta «Siguiente versión», borra el canal de tools antiguo si nada vivo lo usa,
   y hace que la release falle si falta un secreto.
4. Añade Test/main/DinamicProxyContractTest.php si el plugin no tiene ya ese test.
5. Muestra lo que queda y no se puede decidir solo (plazos vagos, ficheros, vendorizados...).

No hace commits ni toca nada fuera de --plugin.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

COPY = [
    '.github/workflows/hygiene.yml',
    'scripts/ci/plugin_hygiene.py',
    'scripts/ci/test_plugin_hygiene.py',
    'scripts/ci/check_release_fails_closed.py',
    'scripts/ci/test_check_release_fails_closed.py',
    'scripts/template/apply_hygiene.py',
]
PROXY_TEST = 'Test/main/DinamicProxyContractTest.php'


def run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result


def tracked(plugin: Path) -> list[str]:
    out = subprocess.run(['git', '-C', str(plugin), 'ls-files'], capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line]


def dependabot(plugin: Path) -> str:
    files = tracked(plugin)
    entries = [('github-actions', '/')]
    for rel in files:
        name = Path(rel).name
        parent = Path(rel).parent.as_posix()
        folder = '/' if parent == '.' else '/' + parent
        if 'node_modules' in rel:
            continue
        if name == 'composer.json':
            entries.append(('composer', folder))
        elif name == 'package.json':
            entries.append(('npm', folder))
        elif name.startswith('Dockerfile'):
            entries.append(('docker', folder))
        elif re.match(r'^requirements.*\.txt$', name):
            entries.append(('pip', folder))
    seen = []
    for entry in entries:
        if entry not in seen:
            seen.append(entry)
    lines = [
        '# Actualización programada de dependencias (BEP-4359), generada por scripts/template/apply_hygiene.py.',
        '# Una mayor que se queda atrás lleva su motivo en .beply/dependencies.json (reason).',
        'version: 2',
        'updates:',
    ]
    for ecosystem, folder in seen:
        lines += [
            f'  - package-ecosystem: {ecosystem}',
            f'    directory: {folder or "/"}',
            '    schedule:',
            '      interval: monthly',
            '    open-pull-requests-limit: 5',
            '    labels: [dependencias]',
        ]
    return '\n'.join(lines) + '\n'


def oldest_changelog_version(plugin: Path) -> str | None:
    path = plugin / 'CHANGELOG.md'
    if not path.exists():
        return None
    versions = re.findall(r'^#{2,3}\s*\[?v?((?:0|[1-9][0-9]*)\.[0-9]+)\]?(?:\s|$|[-—–:(])', path.read_text(encoding='utf-8'), re.MULTILINE)
    if not versions:
        return None
    return 'v' + min(versions, key=lambda v: tuple(int(p) for p in v.split('.')))


def proxy_test_target(plugin: Path) -> str:
    config = plugin / 'phpunit.unit.xml.dist'
    if config.exists():
        directories = re.findall(r'<directory[^>]*>([^<]+)</directory>', config.read_text(encoding='utf-8'))
        for directory in directories:
            directory = directory.strip().rstrip('/')
            if directory in ('Test/main', 'Test'):
                return f'{directory}/DinamicProxyContractTest.php'
        if directories:
            return f'{directories[0].strip().rstrip("/")}/DinamicProxyContractTest.php'
    for folder in ('Test/main', 'Test/Unit', 'Tests/Unit'):
        if (plugin / folder).is_dir():
            return f'{folder}/DinamicProxyContractTest.php'
    return PROXY_TEST


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--template', required=True, type=Path)
    parser.add_argument('--plugin', required=True, type=Path)
    args = parser.parse_args(argv)
    template = args.template.resolve()
    plugin = args.plugin.resolve()
    ini = (plugin / 'facturascripts.ini').read_text(encoding='utf-8')
    name_match = re.search(r'^\s*name\s*=\s*"?([A-Za-z0-9_]+)"?', ini, re.MULTILINE)
    if not name_match:
        print('ERROR: facturascripts.ini sin name')
        return 2
    name = name_match.group(1)
    if template == plugin:
        print('ERROR: --plugin no puede ser la plantilla')
        return 2

    for rel in COPY:
        target = plugin / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(template / rel, target)
        print(f'copiado {rel}')

    if not (plugin / '.github/dependabot.yml').exists():
        (plugin / '.github/dependabot.yml').write_text(dependabot(plugin), encoding='utf-8')
        print('creado .github/dependabot.yml')
    if not (plugin / '.beply/dependencies.json').exists():
        shutil.copyfile(template / '.beply/dependencies.json', plugin / '.beply/dependencies.json')
        print('creado .beply/dependencies.json')
    hygiene_config = plugin / '.beply/hygiene.json'
    if not hygiene_config.exists():
        config = {'people': ['Tono', 'Saúl', 'Saul', 'Natalia'], 'files': {'allow': []}}
        since = oldest_changelog_version(plugin)
        if since:
            config['changelogSinceTag'] = since
        hygiene_config.write_text(json.dumps(config, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        print(f'creado .beply/hygiene.json (CHANGELOG exigido desde {since})')

    script = ['python3', 'scripts/ci/plugin_hygiene.py']
    for check in ['final', 'files', 'deuda', 'legacy-tools']:
        run(script + [check, '--fix'], plugin)
    if not (plugin / 'Tools/README.md').exists() and (plugin / 'Lib/BeplyToolProvider.php').exists():
        (plugin / 'Tools').mkdir(exist_ok=True)
        shutil.copyfile(template / 'Tools/README.md', plugin / 'Tools/README.md')
        print('creado Tools/README.md (contrato beply.tools/v1)')
    run(['python3', 'scripts/ci/check_release_fails_closed.py', '--fix'], plugin)

    has_proxy_test = any(
        'testLibClassesAreNotFinalForDinamicProxies' in (plugin / rel).read_text(encoding='utf-8', errors='ignore')
        for rel in tracked(plugin) if rel.startswith(('Test/', 'Tests/')) and rel.endswith('.php')
    )
    if not has_proxy_test:
        target = plugin / proxy_test_target(plugin)
        target.parent.mkdir(parents=True, exist_ok=True)
        source = (template / PROXY_TEST).read_text(encoding='utf-8')
        target.write_text(source.replace('FacturaScripts\\Test\\Plugins\\BeplyPluginTemplate', f'FacturaScripts\\Test\\Plugins\\{name}'), encoding='utf-8')
        print(f'creado {target.relative_to(plugin)}')

    print('\n== Estado tras aplicar (lo que queda necesita decisión o trabajo manual) ==')
    subprocess.run(['git', '-C', str(plugin), 'add', '-N', '.'], check=False)
    result = run(script + ['all'], plugin)
    release = run(['python3', 'scripts/ci/check_release_fails_closed.py'], plugin)
    return 1 if result.returncode or release.returncode else 0


if __name__ == '__main__':
    sys.exit(main())
