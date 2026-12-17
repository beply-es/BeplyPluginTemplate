#!/usr/bin/env python3
"""Suelo común de cobertura de un plugin Beply (BEP-4786, auditoría E12).

Combina uno o varios Clover (unit + runtime, y el del servidor PHP del E2E si lo hay), mide las
líneas del producto (Controller, Extension, Lib, Model, Worker, Mod, Init.php, Cron.php; mismo
inventario que assert-coverage.php de beply-dev-fs) y falla si:

  COV10  falta .beply/coverage-floor.json o es inválido ({"schema":1,"lines":<0-100>,"target":100});
  COV11  la cobertura de líneas medida está por debajo del suelo declarado;
  COV12  el suelo baja respecto a la rama base (--base-floor): el suelo solo sube (17-testing §1);
  COV13  un fichero de producto con código no aparece en el Clover (no aprueba por ausencia);
  COV14  aviso: lo medido supera el suelo en más de 2 puntos; sube el suelo (--update lo reescribe).

Uso:
  python3 coverage_floor.py --root Plugins/MiPlugin --clover unit.xml --clover runtime.xml \
      [--base-floor base-floor.json] [--update] [--json evidencia.json]
Solo biblioteca estándar.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

FLOOR_FILE = ".beply/coverage-floor.json"
PRODUCT_DIRS = ("Controller", "Extension", "Lib", "Model", "Worker", "Mod")
PRODUCT_FILES = ("Init.php", "Cron.php")
SLACK = 2.0


def product_files(root: Path) -> list[str]:
    out = []
    for name in PRODUCT_DIRS:
        base = root / name
        if base.is_dir():
            out += [p.relative_to(root).as_posix() for p in sorted(base.rglob("*.php"))]
    out += [name for name in PRODUCT_FILES if (root / name).is_file()]
    return out


def has_executable_code(path: Path) -> bool:
    text = path.read_text(encoding="utf-8", errors="replace")
    if re.search(r"^\s*(?:abstract\s+|final\s+)?interface\s+\w+", text, re.M):
        return False
    return bool(re.search(r"function\s+\w+\s*\([^)]*\)[^{;]*\{", text))


def load_clovers(paths: list[Path], root: Path) -> dict[str, dict[int, bool]]:
    """{ruta relativa al plugin: {línea: cubierta}} combinando todos los Clover."""
    merged: dict[str, dict[int, bool]] = {}
    marker = "/" + root.name + "/"
    for path in paths:
        tree = ET.parse(path)
        for file_el in tree.iter("file"):
            name = (file_el.get("name") or "").replace("\\", "/")
            if marker in name:
                # El checkout del runner repite el nombre (/_work/<Repo>/<Repo>/facturascripts/Plugins/<Repo>/):
                # la carpeta del plugin es la última aparición, no la primera.
                rel = name.rsplit(marker, 1)[1]
            elif name.startswith(str(root) + "/"):
                rel = name[len(str(root)) + 1:]
            else:
                continue
            lines = merged.setdefault(rel, {})
            for line in file_el.iter("line"):
                if line.get("type") != "stmt":
                    continue
                num = int(line.get("num", "0"))
                lines[num] = lines.get(num, False) or int(line.get("count", "0")) > 0
    return merged


def load_floor(path: Path) -> tuple[dict | None, str | None]:
    if not path.is_file():
        return None, f"falta {FLOOR_FILE}: declara el suelo de cobertura de líneas"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return None, f"{FLOOR_FILE}: JSON inválido ({exc})"
    lines = data.get("lines") if isinstance(data, dict) else None
    if data.get("schema") != 1 or not isinstance(lines, (int, float)) or not 0 <= lines <= 100:
        return None, f"{FLOOR_FILE}: necesita schema 1 y lines entre 0 y 100"
    return data, None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Suelo común de cobertura (BEP-4786)")
    parser.add_argument("--root", required=True, help="carpeta del plugin")
    parser.add_argument("--clover", action="append", default=[], required=True)
    parser.add_argument("--base-floor", help="coverage-floor.json de la rama base (ratchet)")
    parser.add_argument("--update", action="store_true", help="fija el suelo en lo medido (redondeo hacia abajo)")
    parser.add_argument("--json", help="evidencia en JSON")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    errors: list[str] = []
    warnings: list[str] = []

    clovers = [Path(p) for p in args.clover if Path(p).is_file()]
    if not clovers:
        print("::error::COV10 no hay ningún Clover que medir (¿no se ejecutó PHPUnit con cobertura?)")
        return 1
    merged = load_clovers(clovers, root)

    inventory = product_files(root)
    inventory = [rel for rel in inventory if "/" in rel or rel in merged]
    missing = [rel for rel in inventory if rel not in merged and has_executable_code(root / rel)]
    for rel in missing:
        errors.append(f"COV13 {rel} no aparece en el Clover: cuenta como no cubierto; incluye el producto en la cobertura (--coverage-filter)")
    statements = 0
    covered = 0
    for rel in inventory:
        lines = merged.get(rel, {})
        statements += len(lines)
        covered += sum(1 for ok in lines.values() if ok)
    # Los que faltan cuentan con al menos una línea sin cubrir: nunca aprueban por ausencia.
    statements += len(missing)
    measured = 100.0 * covered / statements if statements else 0.0

    floor_path = root / FLOOR_FILE
    if args.update:
        floor = {"schema": 1, "lines": float(int(measured * 100) / 100), "target": 100,
                 "updatedAt": date.today().isoformat()}
        old, _ = load_floor(floor_path)
        if old and old.get("lines", 0) > floor["lines"]:
            floor["lines"] = old["lines"]
        floor_path.parent.mkdir(parents=True, exist_ok=True)
        floor_path.write_text(json.dumps(floor, indent=2) + "\n", encoding="utf-8")
        print(f"Suelo fijado en {floor['lines']:.2f} % ({covered}/{statements} líneas)")

    floor, err = load_floor(floor_path)
    if err:
        errors.append(f"COV10 {err}")
    else:
        if measured + 1e-6 < floor["lines"]:
            errors.append(f"COV11 cobertura de líneas {measured:.2f} % por debajo del suelo {floor['lines']:.2f} % "
                          f"({covered}/{statements})")
        elif measured - floor["lines"] > SLACK:
            warnings.append(f"COV14 lo medido ({measured:.2f} %) supera el suelo ({floor['lines']:.2f} %): súbelo")
        if args.base_floor and Path(args.base_floor).is_file():
            base, base_err = load_floor(Path(args.base_floor))
            if not base_err and floor["lines"] + 1e-6 < base["lines"]:
                errors.append(f"COV12 el suelo baja de {base['lines']:.2f} % a {floor['lines']:.2f} %: solo puede subir")

    for msg in errors:
        print(f"::error::{msg}")
    for msg in warnings:
        print(f"::warning::{msg}")
    if args.json:
        Path(args.json).write_text(json.dumps({
            "measuredLines": round(measured, 2), "coveredStatements": covered, "statements": statements,
            "floor": floor, "missingFromClover": missing, "errors": errors, "warnings": warnings,
        }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    state = "FALLA" if errors else "OK"
    floor_txt = f"{floor['lines']:.2f} %" if floor else "sin suelo"
    print(f"Cobertura {state}: {measured:.2f} % de líneas ({covered}/{statements}), suelo {floor_txt}, objetivo 100 %")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
