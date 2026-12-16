#!/usr/bin/env python3
"""Política común de cores FacturaScripts en el CI de los plugins (BEP-4357, BEP-4781).

Todo plugin prueba, con resultado obligatorio, en los tres cores de la política:

  v2025.71  core de PROD de Beply
  v2026.72  última estable de FacturaScripts
  v2026.8   siguiente core (decisión de Tono 14-12-2026: obligatorio, ya no «canary»)

Modos:
  check  (por defecto)  falla si .beply/facturascripts-matrix.json o una matriz fija de
                        .github/workflows/*.yml deja fuera un core obligatorio o lo marca canary /
                        required:false. Es el «check en CI que impide volver atrás».
  --emit                escribe en stdout `fs_matrix=<json>` para $GITHUB_OUTPUT: lista de
                        {"ref", "php"} de los cores obligatorios (lo usan los workflows comunes).
  --fix                 reescribe la matriz JSON y las matrices fijas de los workflows para que
                        cumplan (lo usa scripts/template/apply_common_ci.py).

Solo biblioteca estándar. Uso: python3 facturascripts_matrix_policy.py [--root DIR] [--emit|--fix]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

MATRIX_FILE = ".beply/facturascripts-matrix.json"
POLICY = (
    {"ref": "v2025.71", "role": "beply-prod", "php": "8.2"},
    {"ref": "v2026.72", "role": "latest-stable", "php": "8.2"},
    {"ref": "v2026.8", "role": "next-required", "php": "8.4"},
)
REQUIRED_REFS = tuple(item["ref"] for item in POLICY)
DEFAULT_REF = POLICY[0]["ref"]
REF_RE = re.compile(r"^v\d{4}\.\d{1,3}$")
# Línea de una matriz fija: «- facturascripts-ref: 'v2026.8'» o «facturascripts-ref: v2026.8».
REF_LINE_RE = re.compile(r"^(?P<indent>\s*)(?P<dash>-\s+)?facturascripts-ref:\s*['\"]?(?P<ref>v\d{4}\.\d{1,3})['\"]?\s*(#.*)?$")
CANARY_TRUE_RE = re.compile(r"^(?P<lead>\s*canary:\s*)true\b(?P<rest>.*)$")
REQUIRED_FALSE_RE = re.compile(r"^(?P<lead>\s*required:\s*)false\b(?P<rest>.*)$")


def load_matrix(root: Path) -> dict:
    path = root / MATRIX_FILE
    if not path.is_file():
        raise SystemExit(f"ERROR: falta {MATRIX_FILE}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"ERROR: {MATRIX_FILE} no es JSON válido: {exc}")
    if not isinstance(data, dict):
        raise SystemExit(f"ERROR: {MATRIX_FILE} debe ser un objeto")
    return data


def check_matrix(data: dict) -> list[str]:
    errors: list[str] = []
    supported = data.get("supported")
    if not isinstance(supported, list):
        return [f"{MATRIX_FILE}: supported debe ser un array"]
    by_ref = {}
    for item in supported:
        if not isinstance(item, dict) or not isinstance(item.get("ref"), str) or not REF_RE.match(item["ref"]):
            errors.append(f"{MATRIX_FILE}: entrada de supported inválida: {item!r}")
            continue
        if item["ref"] in by_ref:
            errors.append(f"{MATRIX_FILE}: {item['ref']} repetido en supported")
        by_ref[item["ref"]] = item
    for ref in REQUIRED_REFS:
        item = by_ref.get(ref)
        if item is None:
            errors.append(f"{MATRIX_FILE}: falta {ref} en supported (core obligatorio de la política común)")
        elif item.get("required") is not True:
            errors.append(f"{MATRIX_FILE}: {ref} debe tener required: true")
    for item in data.get("canary") or []:
        if isinstance(item, dict) and item.get("ref") in REQUIRED_REFS:
            errors.append(f"{MATRIX_FILE}: {item['ref']} está en canary; es obligatorio y va en supported")
    if data.get("defaultRef") != DEFAULT_REF:
        errors.append(f"{MATRIX_FILE}: defaultRef debe ser {DEFAULT_REF} (core de PROD)")
    return errors


def _matrix_items(lines: list[str]):
    """Devuelve (inicio, fin, ref, indent) de cada item de matriz fija con facturascripts-ref."""
    for idx, line in enumerate(lines):
        match = REF_LINE_RE.match(line)
        if not match:
            continue
        indent = len(match.group("indent"))
        start = idx
        # El item termina en el siguiente «- » con la misma sangría o una línea menos sangrada.
        end = idx + 1
        key_indent = indent + (len(match.group("dash")) if match.group("dash") else 0)
        while end < len(lines):
            nxt = lines[end]
            if nxt.strip() == "" or nxt.lstrip().startswith("#"):
                end += 1
                continue
            cur = len(nxt) - len(nxt.lstrip())
            if cur < key_indent:
                break
            end += 1
        yield start, end, match.group("ref"), match.group("dash") is not None


def check_workflows(root: Path) -> list[str]:
    errors: list[str] = []
    wf_dir = root / ".github" / "workflows"
    if not wf_dir.is_dir():
        return errors
    for path in sorted(wf_dir.glob("*.y*ml")):
        if path.name.startswith("reusable-"):
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        rel = path.relative_to(root).as_posix()
        items = list(_matrix_items(lines))
        listed = {ref for _s, _e, ref, is_item in items if is_item}
        for start, end, ref, is_item in items:
            if ref not in REQUIRED_REFS or not is_item:
                continue
            for offset in range(start, end):
                if CANARY_TRUE_RE.match(lines[offset]) or REQUIRED_FALSE_RE.match(lines[offset]):
                    errors.append(f"{rel}:{offset + 1}: {ref} marcado como canary/opcional; es obligatorio")
        if listed:
            for ref in REQUIRED_REFS:
                if ref not in listed:
                    errors.append(f"{rel}: matriz fija sin {ref} (cores obligatorios: {', '.join(REQUIRED_REFS)})")
    return errors


def emit(data: dict) -> str:
    supported = {item["ref"]: item for item in data.get("supported", []) if isinstance(item, dict)}
    out = []
    for policy in POLICY:
        item = supported.get(policy["ref"], {})
        out.append({"ref": policy["ref"], "php": str(item.get("php") or policy["php"])})
    return "fs_matrix=" + json.dumps(out, separators=(",", ":"))


def fix_matrix(root: Path) -> bool:
    path = root / MATRIX_FILE
    data = load_matrix(root)
    before = json.dumps(data, sort_keys=True)
    canary = [item for item in (data.get("canary") or []) if isinstance(item, dict)]
    supported = [item for item in (data.get("supported") or []) if isinstance(item, dict)]
    by_ref = {item.get("ref"): item for item in supported}
    canary_by_ref = {item.get("ref"): item for item in canary}
    new_supported = []
    for policy in POLICY:
        item = dict(by_ref.get(policy["ref"]) or {})
        source = canary_by_ref.get(policy["ref"], {})
        php = item.get("php") or source.get("php") or policy["php"]
        new_supported.append({"ref": policy["ref"], "role": policy["role"], "php": str(php), "required": True})
    # Se conservan los cores extra que el plugin ya declaraba (p. ej. uno antiguo con clientes).
    for item in supported:
        if item.get("ref") not in REQUIRED_REFS:
            new_supported.append(item)
    data["supported"] = new_supported
    data["canary"] = [item for item in canary if item.get("ref") not in REQUIRED_REFS]
    data["defaultRef"] = DEFAULT_REF
    php_versions = sorted({str(item["php"]) for item in new_supported if item.get("php")} | set(map(str, data.get("phpVersions") or [])))
    data["phpVersions"] = php_versions
    if json.dumps(data, sort_keys=True) == before:
        return False
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return True


def fix_workflows(root: Path) -> list[str]:
    changed: list[str] = []
    wf_dir = root / ".github" / "workflows"
    if not wf_dir.is_dir():
        return changed
    for path in sorted(wf_dir.glob("*.y*ml")):
        if path.name.startswith("reusable-"):
            continue
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        touched = False
        for start, end, ref, is_item in list(_matrix_items(lines)):
            if ref not in REQUIRED_REFS or not is_item:
                continue
            for offset in range(start, end):
                for regex, value in ((CANARY_TRUE_RE, "false"), (REQUIRED_FALSE_RE, "true")):
                    match = regex.match(lines[offset])
                    if match:
                        lines[offset] = f"{match.group('lead')}{value}{match.group('rest')}"
                        touched = True
        if touched:
            path.write_text("\n".join(lines) + ("\n" if text.endswith("\n") else ""), encoding="utf-8")
            changed.append(path.relative_to(root).as_posix())
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="raíz del plugin")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--emit", action="store_true")
    mode.add_argument("--fix", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    if args.fix:
        changed = []
        if fix_matrix(root):
            changed.append(MATRIX_FILE)
        changed += fix_workflows(root)
        for item in changed:
            print(f"fixed {item}")
        # Una matriz fija que no lista un core no se puede inventar: se informa y se deja al plugin.
        remaining = check_matrix(load_matrix(root)) + check_workflows(root)
        for err in remaining:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1 if remaining else 0

    data = load_matrix(root)
    errors = check_matrix(data) + check_workflows(root)
    if args.emit:
        if errors:
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        print(emit(data))
        return 0
    for err in errors:
        print(f"::error::{err}")
    if errors:
        print(f"Política de cores: {len(errors)} errores. Arreglo: python3 facturascripts_matrix_policy.py --fix")
        return 1
    print(f"Política de cores OK: {', '.join(REQUIRED_REFS)} obligatorios")
    return 0


if __name__ == "__main__":
    sys.exit(main())
