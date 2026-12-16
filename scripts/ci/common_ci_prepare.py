#!/usr/bin/env python3
"""Salidas comunes de los workflows reutilizables reusable-plugin-*.yml (job «prepare»).

Escribe en $GITHUB_OUTPUT (o stdout):
  plugin_folder, fs_matrix          política de cores (facturascripts_matrix_policy.py --emit)
  fs_default_ref, fs_default_php    core de PROD (primero de la política)
  deps, dependency_folders, plugin_folders, dep1_secret..dep4_secret   .beply/ci-dependencies.json
  partners, partner_count           .beply/coexistence.json (socios de convivencia)
Y comprueba que el workflow que llama fija la plantilla en el mismo SHA que pasa en template_ref
(si no, los scripts y el workflow serían de versiones distintas).

Uso: python3 common_ci_prepare.py --root . --plugin-folder X --template-ref <sha40> [--caller-glob ...]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import facturascripts_matrix_policy as policy  # noqa: E402

FOLDER = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
REPOSITORY = re.compile(r"^beply-es/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
SHA = re.compile(r"^[0-9a-f]{40}$")
SECRET = re.compile(r"^BEPLY_[A-Z0-9]+(?:_[A-Z0-9]+)*_READ_KEY$")
USES_RE = re.compile(r"uses:\s*beply-es/BeplyPluginTemplate/\.github/workflows/(reusable-plugin-[a-z-]+\.yml)@([0-9A-Za-z._/-]+)")


def plugin_entries(path: Path, key: str, plugin_folder: str) -> list[dict]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != 1 or not isinstance(data.get(key), list):
        raise ValueError(f"{path.name}: schema 1 y {key} como array")
    out = []
    for idx, item in enumerate(data[key]):
        where = f"{path.name}: {key}[{idx}]"
        repo, ref, folder, secret = (item.get(k) for k in ("repository", "ref", "folder", "sshKeySecret"))
        if not isinstance(repo, str) or not REPOSITORY.match(repo):
            raise ValueError(f"{where}: repository debe ser beply-es/<repo>")
        if not isinstance(ref, str) or not SHA.match(ref):
            raise ValueError(f"{where}: ref debe ser un commit de 40 hex")
        if not isinstance(folder, str) or not FOLDER.match(folder) or folder == plugin_folder:
            raise ValueError(f"{where}: folder inválida")
        if not isinstance(secret, str) or not SECRET.match(secret):
            raise ValueError(f"{where}: sshKeySecret debe ser BEPLY_<REPO>_READ_KEY")
        out.append({"repository": repo, "ref": ref, "folder": folder, "sshKeySecret": secret})
    if len(out) > 4:
        raise ValueError(f"{path.name}: como mucho 4 entradas en {key}")
    return out


def check_caller_pin(root: Path, template_ref: str) -> list[str]:
    errors = []
    for path in sorted((root / ".github" / "workflows").glob("*.y*ml")):
        for match in USES_RE.finditer(path.read_text(encoding="utf-8")):
            if match.group(2) != template_ref:
                errors.append(f"{path.name}: {match.group(1)}@{match.group(2)} no coincide con template_ref {template_ref}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".")
    parser.add_argument("--plugin-folder", required=True)
    parser.add_argument("--template-ref", required=True)
    parser.add_argument("--self-template", action="store_true", help="la propia plantilla (no exige pin)")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    errors: list[str] = []
    if not FOLDER.match(args.plugin_folder):
        errors.append("plugin_folder inválida")
    if not SHA.match(args.template_ref):
        errors.append("template_ref debe ser el SHA de 40 hex de BeplyPluginTemplate (el mismo del uses:)")
    elif not args.self_template:
        errors += check_caller_pin(root, args.template_ref)

    data = policy.load_matrix(root)
    errors += policy.check_matrix(data) + policy.check_workflows(root)
    try:
        deps = plugin_entries(root / ".beply" / "ci-dependencies.json", "plugins", args.plugin_folder)
        partners = plugin_entries(root / ".beply" / "coexistence.json", "partners", args.plugin_folder)
    except (ValueError, json.JSONDecodeError) as exc:
        errors.append(str(exc))
        deps, partners = [], []
    if errors:
        for err in errors:
            print(f"::error::{err}")
        return 1

    matrix = json.loads(policy.emit(data).split("=", 1)[1])
    lines = [
        f"plugin_folder={args.plugin_folder}",
        f"fs_matrix={json.dumps(matrix, separators=(',', ':'))}",
        f"fs_default_ref={matrix[0]['ref']}",
        f"fs_default_php={matrix[0]['php']}",
        f"deps={json.dumps(deps, separators=(',', ':'))}",
        f"dependency_folders={','.join(d['folder'] for d in deps)}",
        f"plugin_folders={','.join([args.plugin_folder] + [d['folder'] for d in deps])}",
        f"partners={json.dumps(partners, separators=(',', ':'))}",
        f"partner_count={len(partners)}",
    ]
    for slot in range(4):
        lines.append(f"dep{slot + 1}_secret={deps[slot]['sshKeySecret'] if slot < len(deps) else ''}")
    output = "\n".join(lines) + "\n"
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(output)
    print(output, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
