#!/usr/bin/env python3
"""Resultado obligatorio del E2E Playwright de un plugin (BEP-4781, auditoría E2/E9).

Dos pasos:
  inventory  Antes de ejecutar: todo *.spec.(ts|js|mjs|cjs) bajo tests/e2e debe estar en el
             listado de Playwright (`npx playwright test --list --reporter=json`). Un spec que la
             config deja fuera (testMatch/testIgnore/projects) es un spec que nunca corre: E2E10.
             Excepción solo con motivo en .beply/e2e-excluded.json:
               {"schema": 1, "excluded": [{"spec": "tests/e2e/x.spec.ts", "reason": "…", "owner": "tono"}]}
  result     Después: el informe JSON de Playwright debe tener tests ejecutados (E2E11), ninguno
             fallido (E2E12), ninguno saltado (E2E13: un test saltado no es un resultado) y cubrir
             todos los specs del inventario (E2E14).

Uso:
  python3 e2e_result_gate.py inventory --root Plugins/X --list list.json
  python3 e2e_result_gate.py result --root Plugins/X --report report.json [--list list.json]
Solo biblioteca estándar.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SPEC_SUFFIXES = (".spec.ts", ".spec.js", ".spec.mjs", ".spec.cjs")
SKIP = {"node_modules", "test-results", "playwright-report"}


def spec_files(root: Path) -> list[str]:
    base = root / "tests" / "e2e"
    if not base.is_dir():
        return []
    out = []
    for path in sorted(base.rglob("*")):
        if path.is_file() and path.name.endswith(SPEC_SUFFIXES) and not any(p in SKIP for p in path.parts):
            out.append(path.relative_to(root).as_posix())
    return out


def excluded(root: Path) -> dict[str, str]:
    path = root / ".beply" / "e2e-excluded.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {item["spec"]: item["reason"] for item in data.get("excluded", [])
            if item.get("spec") and str(item.get("reason", "")).strip()}


def walk(suites, out_files: set[str], tests: list[dict]):
    for suite in suites or []:
        if suite.get("file"):
            out_files.add(suite["file"])
        for spec in suite.get("specs", []) or []:
            if spec.get("file"):
                out_files.add(spec["file"])
            for test in spec.get("tests", []) or []:
                tests.append({"file": spec.get("file") or suite.get("file"), "title": spec.get("title"),
                              "status": test.get("status"),
                              "results": [r.get("status") for r in test.get("results", []) or []]})
        walk(suite.get("suites"), out_files, tests)


def listed(report_path: Path, root: Path) -> tuple[set[str], list[dict]]:
    data = json.loads(report_path.read_text(encoding="utf-8"))
    files: set[str] = set()
    tests: list[dict] = []
    walk(data.get("suites"), files, tests)
    test_dir = (data.get("config") or {}).get("rootDir") or ""
    norm = set()
    for item in files:
        candidate = Path(test_dir, item) if test_dir and not Path(item).is_absolute() else Path(item)
        try:
            norm.add(candidate.resolve().relative_to(root.resolve()).as_posix())
        except ValueError:
            norm.add(("tests/e2e/" + item) if not item.startswith("tests/") else item)
    return norm, tests


def cmd_inventory(root: Path, list_path: Path) -> list[str]:
    errors = []
    specs = spec_files(root)
    if not specs:
        return ["E2E10 no hay specs Playwright en tests/e2e: el E2E es obligatorio"]
    files, tests = listed(list_path, root)
    skip = excluded(root)
    for spec in specs:
        if spec not in files and spec not in skip:
            errors.append(f"E2E10 {spec} no lo ejecuta la config de Playwright (testMatch/testIgnore/projects); "
                          "inclúyelo o decláralo con motivo en .beply/e2e-excluded.json")
    if not tests:
        errors.append("E2E10 Playwright no lista ningún test")
    print(f"Inventario E2E: {len(specs)} specs, {len(files)} en la config, {len(tests)} tests, {len(skip)} excluidos con motivo")
    return errors


def cmd_result(root: Path, report_path: Path, list_path: Path | None) -> list[str]:
    errors = []
    data = json.loads(report_path.read_text(encoding="utf-8"))
    stats = data.get("stats") or {}
    files, tests = listed(report_path, root)
    ran = [t for t in tests if t["status"] != "skipped"]
    if not ran:
        errors.append("E2E11 no se ejecutó ningún test E2E")
    failed = [t for t in tests if t["status"] == "unexpected"]
    skipped = [t for t in tests if t["status"] == "skipped"]
    for t in failed[:20]:
        errors.append(f"E2E12 falla: {t['file']} › {t['title']}")
    for t in skipped[:20]:
        errors.append(f"E2E13 saltado (no es un resultado): {t['file']} › {t['title']}")
    if list_path is not None:
        expected, _ = listed(list_path, root)
        for spec in sorted(expected - files):
            errors.append(f"E2E14 {spec} estaba en el inventario y no tiene resultado")
    flaky = [t for t in tests if t["status"] == "flaky"]
    for t in flaky[:10]:
        print(f"::warning::E2E15 inestable (pasó al reintentar): {t['file']} › {t['title']}")
    print(f"Resultado E2E: {len(ran)} ejecutados, {len(failed)} fallidos, {len(skipped)} saltados, "
          f"{len(flaky)} inestables (stats: {json.dumps(stats)})")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gate de resultado E2E (BEP-4781)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_inv = sub.add_parser("inventory")
    p_inv.add_argument("--root", required=True)
    p_inv.add_argument("--list", required=True)
    p_res = sub.add_parser("result")
    p_res.add_argument("--root", required=True)
    p_res.add_argument("--report", required=True)
    p_res.add_argument("--list")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.cmd == "inventory":
        errors = cmd_inventory(root, Path(args.list))
    else:
        errors = cmd_result(root, Path(args.report), Path(args.list) if args.list else None)
    for msg in errors:
        print(f"::error::{msg}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
