#!/usr/bin/env python3
"""Una release que no publica no puede salir en verde (BEP-4785).

Revisa los workflows de release de un plugin (o de la plantilla) y falla si:

- un paso de subida al catálogo termina con `exit 0` cuando falta un secreto
  («not configured… Skipping»): la release sale verde sin subir nada;
- la lectura de identidad del catálogo DEV (`release-witness`) manda `releaseTrack`
  sin `sourceReleaseTag`/`sourceBranch`: el backend responde 400
  («Ownership lookup must omit releaseTrack») y ninguna versión llega a DEV;
- el workflow de release no llama al workflow común de la plantilla (aviso: el
  flujo antiguo sube `main-<sha>` a DEV y el backend lo rechaza con
  RELEASE_PROVENANCE_RELEASE_NOT_FOUND).

Con --fix convierte los `exit 0` de secreto ausente en `exit 1` con `::error::`.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SKIP_MESSAGE_RE = re.compile(r'echo\s+"::warning::([^"]*(?:not configured|no configurad)[^"]*)"', re.IGNORECASE)
REUSABLE_RE = re.compile(r'uses:\s*(?:\./|beply-es/BeplyPluginTemplate/)\.github/workflows/reusable-immutable-plugin-candidate\.yml')
WITNESS_RE = re.compile(r'/api/v1/plugins/release-witness')


def scan(path: Path, fix: bool) -> tuple[list[str], list[str], bool]:
    errors: list[str] = []
    warnings: list[str] = []
    text = path.read_text(encoding='utf-8')
    lines = text.splitlines(keepends=True)
    changed = False
    for index, line in enumerate(lines):
        match = SKIP_MESSAGE_RE.search(line)
        if not match:
            continue
        for offset in range(1, 4):
            if index + offset >= len(lines):
                break
            follow = lines[index + offset]
            if re.match(r'^\s*exit\s+0\s*$', follow):
                where = f'{path}:{index + offset + 1}'
                if fix:
                    message = match.group(1).replace('Skipping', 'Refusing to skip').replace('"', "'")
                    lines[index] = line.replace(f'::warning::{match.group(1)}', f'::error::{message} La release no puede salir en verde sin publicar (BEP-4785).')
                    lines[index + offset] = follow.replace('exit 0', 'exit 1')
                    changed = True
                else:
                    errors.append(f'{where}: la subida se salta con exit 0 si falta un secreto («{match.group(1)}»); debe fallar (exit 1)')
                break
    joined = ''.join(lines)
    for match in WITNESS_RE.finditer(joined):
        start = joined.rfind('curl', 0, match.start())
        block = joined[start: match.end()]
        if 'releaseTrack=' in block and 'sourceReleaseTag=' not in block:
            line_no = joined[: match.start()].count('\n') + 1
            errors.append(f'{path}:{line_no}: release-witness con releaseTrack y sin sourceReleaseTag/sourceBranch: el backend responde 400')
    is_release = path.name == 'release.yml'
    if is_release and not REUSABLE_RE.search(joined):
        warnings.append(f'{path}: release propia en lugar del workflow común reusable-immutable-plugin-candidate.yml (migrar en las olas 1-2)')
    if fix and changed:
        path.write_text(joined, encoding='utf-8')
    return errors, warnings, changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', default='.')
    parser.add_argument('--fix', action='store_true')
    args = parser.parse_args(argv)
    root = Path(args.root)
    workflows = sorted((root / '.github/workflows').glob('*.y*ml'))
    targets = [w for w in workflows if w.name == 'release.yml' or 'release' in w.name or 'candidate' in w.name]
    gha = __import__('os').environ.get('GITHUB_ACTIONS') == 'true'
    errors: list[str] = []
    for workflow in targets:
        found, warnings, changed = scan(workflow, args.fix)
        errors.extend(found)
        for warning in warnings:
            print(f'::warning::{warning}' if gha else f'AVISO {warning}')
        if changed:
            print(f'ARREGLADO {workflow}: los secretos ausentes ahora hacen fallar la release')
    for error in errors:
        print(f'::error::{error}' if gha else f'ERROR {error}')
    print(f'{"FALLA" if errors else "OK"} [release-fails-closed] {len(errors)} errores en {len(targets)} workflows')
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
