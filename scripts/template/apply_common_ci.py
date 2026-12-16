#!/usr/bin/env python3
"""Aplica el CI común de la Ola 0 a un plugin (BEP-4357, 4781, 4782, 4783, 4784, 4786, 4639).

Qué hace en el checkout del plugin (no hace commit, push ni nada remoto salvo leer SHAs con gh):
  1. Política de cores: 2025.71, 2026.72 y 2026.8 obligatorios en .beply/facturascripts-matrix.json
     y en las matrices fijas de los workflows (quita canary/required:false de esos tres).
  2. Escribe .github/workflows/beply-common-ci.yml, que llama por SHA a los tres workflows
     reutilizables de BeplyPluginTemplate (quality, e2e y, si hay socios, coexistence) en push,
     PR, tags y cada noche.
  3. .beply/coverage-floor.json si falta (suelo inicial: --coverage-floor o --clover medido).
  4. .beply/coexistence.json con las parejas conflictivas de la auditoría E4 (o --partner).
  5. Con --mark-static-contracts, marca los tests que leen el código (TST10) como contrato
     estático: siguen ejecutándose, pero ya no cuentan como cobertura ni valen para la matriz.
  6. Informe: hallazgos de check_i18n.py y check_tests_quality.py para el bloque del plugin.

Uso:
  python3 scripts/template/apply_common_ci.py --plugin /ruta/Plugin [--template-ref <sha40>]
      [--core-translations /ruta/core-2025.71/Core/Translation] [--coverage-floor 35.5]
      [--partner Folder=beply-es/Repo] [--mark-static-contracts] [--dry-run]
Sin --template-ref usa el HEAD del checkout de la plantilla donde vive este script.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

TEMPLATE_ROOT = Path(__file__).resolve().parents[2]
CI = TEMPLATE_ROOT / "scripts" / "ci"
sys.path.insert(0, str(CI))
import check_i18n  # noqa: E402
import check_tests_quality  # noqa: E402
import facturascripts_matrix_policy as policy  # noqa: E402

# Parejas que se pisan (auditoría BEP-3988, apartado Testing E4). folder -> repo.
AUDIT_PARTNERS = {
    "BeplyTesoreria": {"PlazosPago": "beply-es/PlazosPago", "BeplyAnticipos": "beply-es/BeplyAnticipos"},
    "PlazosPago": {"BeplyTesoreria": "beply-es/BeplyTesoreria"},
    "BeplyAnticipos": {"BeplyTesoreria": "beply-es/BeplyTesoreria"},
    "StockAvanzado": {"BeplyTrazabilidad": "beply-es/BeplyTrazabilidad"},
    "BeplyTrazabilidad": {"StockAvanzado": "beply-es/StockAvanzado"},
}
CALLER = ".github/workflows/beply-common-ci.yml"


def caller_yaml(sha: str, with_coexistence: bool) -> str:
    base = "beply-es/BeplyPluginTemplate/.github/workflows"
    coexistence = f"""
  coexistence:
    name: Coexistence
    uses: {base}/reusable-plugin-coexistence.yml@{sha}
    with:
      template_ref: {sha}
    secrets: inherit
""" if with_coexistence else ""
    return f"""# Generado por BeplyPluginTemplate scripts/template/apply_common_ci.py: no editar a mano.
# CI común de todos los plugins (Ola 0, auditoría BEP-3988): política de cores 2025.71 +
# 2026.72 + 2026.8, traducciones, calidad de tests, suelo de cobertura, E2E Playwright con
# resultado obligatorio y convivencia. Para subir de versión de plantilla, vuelve a ejecutar
# el script con el nuevo --template-ref (el @ y template_ref deben ser el mismo SHA).
name: Beply Common CI

on:
  push:
    branches:
      - main
    tags:
      - 'v*'
  pull_request:
  workflow_dispatch:
  schedule:
    - cron: '23 2 * * *'

concurrency:
  group: beply-common-ci-${{{{ github.event.repository.name }}}}-${{{{ github.event_name == 'pull_request' && format('pr-{{0}}', github.event.pull_request.number) || format('{{0}}-{{1}}', github.event_name, github.ref) }}}}
  cancel-in-progress: ${{{{ github.event_name == 'pull_request' }}}}

permissions:
  contents: read

jobs:
  quality:
    name: Quality
    if: github.event.pull_request.draft != true
    uses: {base}/reusable-plugin-quality.yml@{sha}
    with:
      template_ref: {sha}
    secrets: inherit

  e2e:
    name: E2E
    if: github.event.pull_request.draft != true
    uses: {base}/reusable-plugin-e2e.yml@{sha}
    with:
      template_ref: {sha}
    secrets: inherit
{coexistence}"""


def head_sha(repo: Path) -> str:
    return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()


def remote_main_sha(repository: str) -> str:
    out = subprocess.check_output(["gh", "api", f"repos/{repository}/commits/HEAD", "-q", ".sha"], text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", out):
        raise RuntimeError(f"SHA inválido para {repository}: {out!r}")
    return out


def secret_name(repository: str) -> str:
    return "BEPLY_" + re.sub(r"[^A-Z0-9]+", "_", repository.split("/", 1)[1].upper()).strip("_") + "_READ_KEY"


def write_coexistence(plugin: Path, partners: dict[str, str], dry: bool) -> list[str]:
    path = plugin / ".beply" / "coexistence.json"
    data = {"schema": 1, "partners": []}
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
    known = {p["folder"] for p in data.get("partners", [])}
    added = []
    for folder, repository in partners.items():
        if folder in known:
            continue
        data["partners"].append({"folder": folder, "repository": repository, "ref": remote_main_sha(repository),
                                 "sshKeySecret": secret_name(repository), "accepted": []})
        added.append(folder)
    if added and not dry:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return added


def mark_static_contracts(plugin: Path, findings: list, dry: bool) -> int:
    marked = 0
    by_file: dict[str, list] = {}
    for f in findings:
        if f.rule == "TST10":
            by_file.setdefault(f.file, []).append(f)
    for rel, items in by_file.items():
        path = plugin / rel
        text = path.read_text(encoding="utf-8")
        if path.suffix != ".php":
            note = "// beply-static-contract: lee el código fuente; no cuenta como cobertura (BEP-4783). Sustituir por un test de comportamiento.\n"
            if "beply-static-contract" not in text:
                text = (text.split("\n", 1)[0] + "\n" + note + text.split("\n", 1)[1]) if text.startswith("#!") else note + text
                marked += 1
        else:
            for item in items:
                match = re.match(r"(test\w*)\(\)", item.message)
                if not match:
                    continue
                name = match.group(1)
                fn = re.search(r"(?m)^([ \t]*)public\s+function\s+" + re.escape(name) + r"\s*\(", text)
                if not fn:
                    continue
                indent = fn.group(1)
                before = text[: fn.start()]
                doc_end = before.rstrip().endswith("*/")
                attr = f"{indent}#[\\PHPUnit\\Framework\\Attributes\\Group('static-contract')]\n"
                last = before.rstrip().rsplit("\n", 1)[-1].strip()
                if doc_end and last.startswith("/**"):
                    # Docblock de una línea: /** Texto */ -> multilínea con el grupo.
                    body = last[3:-2].strip()
                    keep = before.rstrip()[: before.rstrip().rfind("\n") + 1]
                    lines_doc = [f"{indent}/**"] + ([f"{indent} * {body}", f"{indent} *"] if body else [])
                    lines_doc += [f"{indent} * @group static-contract", f"{indent} */"]
                    text = keep + "\n".join(lines_doc) + "\n" + attr + text[fn.start():]
                elif doc_end:
                    close_line = before.rstrip().rfind("\n") + 1
                    head = before[:close_line]
                    if "@group static-contract" not in before[before.rfind("/**"):]:
                        head += f"{indent} * @group static-contract\n"
                    text = head + before[close_line:].rstrip() + "\n" + attr + text[fn.start():]
                else:
                    doc = f"{indent}/**\n{indent} * Contrato estático: lee el código fuente, no cuenta como cobertura (BEP-4783).\n{indent} *\n{indent} * @group static-contract\n{indent} */\n"
                    text = before + doc + attr + text[fn.start():]
                marked += 1
        if not dry:
            path.write_text(text, encoding="utf-8")
    return marked


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plugin", required=True)
    parser.add_argument("--template-ref")
    parser.add_argument("--core-translations")
    parser.add_argument("--coverage-floor", type=float)
    parser.add_argument("--partner", action="append", default=[], help="Folder=beply-es/Repo")
    parser.add_argument("--no-audit-partners", action="store_true")
    parser.add_argument("--mark-static-contracts", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    plugin = Path(args.plugin).resolve()
    folder = plugin.name
    ini = plugin / "facturascripts.ini"
    if ini.is_file():
        m = re.search(r"(?m)^name\s*=\s*['\"]?([A-Za-z0-9_]+)", ini.read_text(encoding="utf-8"))
        if m:
            folder = m.group(1)
    sha = args.template_ref or head_sha(TEMPLATE_ROOT)
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        print("ERROR: --template-ref debe ser un SHA de 40 hex", file=sys.stderr)
        return 2
    report: list[str] = [f"Plugin {folder} · plantilla {sha[:12]}"]

    # 1. Política de cores
    if args.dry_run:
        errs = policy.check_matrix(policy.load_matrix(plugin)) + policy.check_workflows(plugin)
        report.append(f"cores: {len(errs)} incumplimientos (se arreglan sin --dry-run)")
    else:
        changed = (["matriz JSON"] if policy.fix_matrix(plugin) else []) + policy.fix_workflows(plugin)
        remaining = policy.check_matrix(policy.load_matrix(plugin)) + policy.check_workflows(plugin)
        report.append(f"cores: arreglado {', '.join(changed) or 'nada'}; pendiente {len(remaining)}")
        report += [f"  · {e}" for e in remaining]

    # 2. Socios de convivencia
    partners = {} if args.no_audit_partners else dict(AUDIT_PARTNERS.get(folder, {}))
    for item in args.partner:
        name, _, repo = item.partition("=")
        partners[name] = repo
    added = write_coexistence(plugin, partners, args.dry_run) if partners else []
    has_coexistence = (plugin / ".beply" / "coexistence.json").is_file() or bool(partners)
    report.append(f"convivencia: {', '.join(partners) or 'sin socios'}" + (f" (añadidos {', '.join(added)})" if added else ""))

    # 3. Workflow que llama a los reutilizables
    caller = plugin / CALLER
    if not args.dry_run:
        caller.parent.mkdir(parents=True, exist_ok=True)
        caller.write_text(caller_yaml(sha, has_coexistence), encoding="utf-8")
    report.append(f"workflow: {CALLER} → quality, e2e{', coexistence' if has_coexistence else ''} @ {sha[:12]}")

    # 4. Suelo de cobertura
    floor = plugin / ".beply" / "coverage-floor.json"
    if not floor.is_file():
        value = args.coverage_floor if args.coverage_floor is not None else 0.0
        if not args.dry_run:
            floor.parent.mkdir(parents=True, exist_ok=True)
            floor.write_text(json.dumps({"schema": 1, "lines": value, "target": 100,
                                         "updatedAt": date.today().isoformat()}, indent=2) + "\n", encoding="utf-8")
        report.append(f"cobertura: suelo inicial {value:.2f} % (súbelo a lo medido en el primer run; solo sube)")
    else:
        report.append("cobertura: suelo ya declarado")

    # 5. Tests
    tq = check_tests_quality.Checker(plugin).run()
    if args.mark_static_contracts:
        n = mark_static_contracts(plugin, tq, args.dry_run)
        report.append(f"tests: {n} tests marcados como contrato estático (no cuentan como cobertura)")
        tq = check_tests_quality.Checker(plugin).run()
    counts: dict[str, int] = {}
    for f in tq:
        counts[f.rule] = counts.get(f.rule, 0) + 1
    report.append("tests: " + (", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "sin hallazgos"))

    # 6. Traducciones
    core = [Path(args.core_translations)] if args.core_translations else []
    i18n = check_i18n.Checker(plugin, core, []).run()
    counts = {}
    for f in i18n:
        counts[f.rule] = counts.get(f.rule, 0) + 1
    report.append("i18n: " + (", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "sin hallazgos")
                  + ("" if core else " (sin core: I18N11 no evaluado)"))

    # 7. Gate de release: el workflow común es aparte de tests.yml
    release = plugin / ".github" / "workflows" / "release.yml"
    if release.is_file() and "reusable-release-tag-gate" in release.read_text(encoding="utf-8"):
        report.append("release: usa reusable-release-tag-gate (solo mira tests.yml); exige Beply Common CI con la protección de rama")

    print("\n".join(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
