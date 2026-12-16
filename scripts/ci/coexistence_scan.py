#!/usr/bin/env python3
"""Convivencia estática entre dos plugins FacturaScripts (BEP-4782, auditoría E4).

FacturaScripts despliega Dinamic/ con «el último plugin gana»: si dos plugins traen la misma
pieza, uno pisa al otro sin aviso. Este escaneo compara el plugin A con el plugin B y falla si
comparten una pieza que se sustituye entera:

  COEX10 error  Controller/<X>.php en los dos (la pantalla de uno desaparece).
  COEX11 error  Model/<X>.php o Table/<x>.xml en los dos (mismo modelo o tabla con dos esquemas).
  COEX12 error  XMLView/<X>.xml o View/<x>.twig en los dos (una vista pisa a la otra).
  COEX13 aviso  Extension/<tipo>/<X>.php en los dos con métodos de mismo nombre (orden de carga).
  COEX14 aviso  Misma clave de Translation/es_ES.json con texto distinto (gana el último).
  COEX15 aviso  Mismo nombre de clase en Lib/ (dos servicios «iguales» que divergen: anticipos).

Un solapamiento conocido y resuelto se declara en .beply/coexistence.json del plugin A:
  {"schema": 1, "partners": [{"folder": "PlazosPago", "repository": "beply-es/PlazosPago",
    "ref": "<sha40>", "sshKeySecret": "BEPLY_PLAZOSPAGO_READ_KEY",
    "accepted": [{"rule": "COEX10", "path": "Controller/ListFormaPago.php",
                  "resolution": "PlazosPago extiende ListFormaPago; Tesorería solo añade pestaña"}]}]}
Sin "resolution" no vale. Uso: python3 coexistence_scan.py --a Plugins/A --b Plugins/B [--json X]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def rel_set(root: Path, folder: str, pattern: str) -> set[str]:
    base = root / folder
    if not base.is_dir():
        return set()
    return {p.relative_to(root).as_posix() for p in base.rglob(pattern) if p.is_file()}


def methods(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return set(re.findall(r"(?:public|protected)\s+function\s+(\w+)\s*\(", text))


def load_accepted(a: Path, b_folder: str) -> dict[tuple[str, str], str]:
    path = a / ".beply" / "coexistence.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for partner in data.get("partners", []):
        if partner.get("folder") != b_folder:
            continue
        for item in partner.get("accepted", []):
            if item.get("rule") and item.get("path") and str(item.get("resolution", "")).strip():
                out[(item["rule"], item["path"])] = item["resolution"]
    return out


def scan(a: Path, b: Path) -> list[dict]:
    findings = []

    def add(rule, level, path, message):
        findings.append({"rule": rule, "level": level, "path": path, "message": message})

    for folder, rule, what in (("Controller", "COEX10", "controlador"), ("Model", "COEX11", "modelo"),
                               ("Table", "COEX11", "tabla"), ("XMLView", "COEX12", "vista XML"),
                               ("View", "COEX12", "vista Twig")):
        pattern = "*.xml" if folder in ("Table", "XMLView") else ("*.twig" if folder == "View" else "*.php")
        for path in sorted(rel_set(a, folder, pattern) & rel_set(b, folder, pattern)):
            if folder == "Model" and "/Join/" in path:
                continue
            add(rule, "error", path, f"{what} {path} en {a.name} y {b.name}: con los dos activos, uno pisa al otro")
    for path in sorted(rel_set(a, "Extension", "*.php") & rel_set(b, "Extension", "*.php")):
        shared = sorted(methods(a / path) & methods(b / path))
        if shared:
            add("COEX13", "warn", path, f"extensión de la misma clase con métodos comunes ({', '.join(shared[:6])}): "
                                        "el resultado depende del orden de carga")
    lib_a = {Path(p).name for p in rel_set(a, "Lib", "*.php")}
    lib_b = {Path(p).name for p in rel_set(b, "Lib", "*.php")}
    for name in sorted(lib_a & lib_b):
        add("COEX15", "warn", f"Lib/**/{name}", f"misma clase {name} en los dos plugins: ¿lógica duplicada que diverge?")
    ta, tb = a / "Translation" / "es_ES.json", b / "Translation" / "es_ES.json"
    if ta.is_file() and tb.is_file():
        da = json.loads(ta.read_text(encoding="utf-8"))
        db = json.loads(tb.read_text(encoding="utf-8"))
        diff = sorted(k for k in set(da) & set(db) if da[k] != db[k])
        if diff:
            add("COEX14", "warn", "Translation/es_ES.json",
                f"{len(diff)} claves con texto distinto (gana el último plugin): {', '.join(diff[:8])}")
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Convivencia entre dos plugins (BEP-4782)")
    parser.add_argument("--a", required=True, help="plugin bajo prueba")
    parser.add_argument("--b", required=True, help="plugin socio")
    parser.add_argument("--json")
    args = parser.parse_args(argv)
    a, b = Path(args.a).resolve(), Path(args.b).resolve()
    accepted = load_accepted(a, b.name)
    findings = scan(a, b)
    errors = 0
    for item in findings:
        resolution = accepted.get((item["rule"], item["path"]))
        if resolution:
            item["accepted"] = resolution
            print(f"::notice::{item['rule']} {item['path']} aceptado: {resolution}")
            continue
        kind = "error" if item["level"] == "error" else "warning"
        errors += item["level"] == "error"
        print(f"::{kind}::{item['rule']} {item['message']}")
    if args.json:
        Path(args.json).write_text(json.dumps(findings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Convivencia {a.name} + {b.name}: {errors} conflictos sin resolver, {len(findings) - errors} avisos/aceptados")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
