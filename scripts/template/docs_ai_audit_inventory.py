#!/usr/bin/env python3
"""Inventory of the docs AI audit condition in plugin release workflows.

Read-only. Classifies how each repo's `.github/workflows/release.yml` decides
between the AI docs audit (`--require-ai`) and the static one, so the move to
the canonical single step (docs/reference/DOCS-AI-AUDIT-PROPAGATION.md) can be
planned and re-checked.

    python3 scripts/template/docs_ai_audit_inventory.py --org beply-es      # uses gh api
    python3 scripts/template/docs_ai_audit_inventory.py --dir ./releases    # <Repo>.yml files
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
from pathlib import Path

CANONICAL_SKIP = re.compile(r"BEPLY_SKIP_DOCS_AI_AUDIT:\s*\$\{\{\s*vars\.BEPLY_SKIP_DOCS_AI_AUDIT\s*\}\}\s*\n\s*run:\s*node scripts/ci/validate-docs-impact\.mjs --require-ai\s*$", re.M)
CALL = re.compile(r"validate-docs-impact\.mjs")

# Ordered: the first rule that matches names the variant.
VARIANTS: list[tuple[str, str, re.Pattern[str]]] = [
    ("fallback-empty-key", "cae en silencio a la estática si la clave (o el modelo) está vacía",
     re.compile(r"BEPLY_DOCS_AI_API_KEY\s*[!=]=\s*''|DOCS_AI_AVAILABLE|-n \"\$\{BEPLY_DOCS_AI_API_KEY")),
    ("shell-skip-var", "omite con BEPLY_SKIP_DOCS_AI_AUDIT evaluada en shell",
     re.compile(r"\"\$\{BEPLY_SKIP_DOCS_AI_AUDIT\}\"\s*=\s*\"true\"")),
    ("input-and-repo-var", "omite con el input skip_docs_ai_audit o la variable de repo",
     re.compile(r"skip_docs_ai_audit[\s\S]*vars\.BEPLY_SKIP_DOCS_AI_AUDIT")),
    ("input-only", "omite solo con el input manual skip_docs_ai_audit",
     re.compile(r"skip_docs_ai_audit")),
    ("static-off-tag", "estática fuera de tag; IA obligatoria en tag (falla sin clave, mensaje genérico)",
     re.compile(r"ref_type\s*!=\s*'tag'")),
]


def classify(text: str) -> tuple[str, str]:
    if "--require-ai" not in text:
        return ("no-ai", "no usa --require-ai")
    if CANONICAL_SKIP.search(text) and len(CALL.findall(text)) == 1:
        return ("canonical", "paso único; decide scripts/ci/docs-audit-credential.mjs")
    for name, description, pattern in VARIANTS:
        if pattern.search(text):
            return (name, description)
    return ("unconditional", "--require-ai sin condición (falla sin clave, mensaje genérico)")


def from_dir(directory: Path) -> dict[str, str]:
    return {path.stem: path.read_text(encoding="utf-8") for path in sorted(directory.glob("*.yml"))}


def from_org(org: str) -> dict[str, str]:
    names = subprocess.run(
        ["gh", "repo", "list", org, "--limit", "500", "--no-archived", "--json", "name", "--jq", ".[].name"],
        check=True, capture_output=True, text=True,
    ).stdout.split()
    found: dict[str, str] = {}
    for name in sorted(names):
        result = subprocess.run(
            ["gh", "api", f"repos/{org}/{name}/contents/.github/workflows/release.yml", "--jq", ".content"],
            capture_output=True, text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            found[name] = base64.b64decode(result.stdout).decode("utf-8", "replace")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--org")
    source.add_argument("--dir", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    releases = from_dir(args.dir) if args.dir else from_org(args.org)
    rows = [(repo, *classify(text)) for repo, text in releases.items()]
    rows = [row for row in rows if row[1] != "no-ai"]
    if args.json:
        print(json.dumps([{"repo": r, "variant": v, "behaviour": d} for r, v, d in rows], ensure_ascii=False, indent=2))
    else:
        print("| Repo | Variante | Comportamiento actual |\n| --- | --- | --- |")
        for repo, variant, description in rows:
            print(f"| {repo} | `{variant}` | {description} |")
        print(f"\n{len(rows)} repos con --require-ai; canónicos: {sum(1 for r in rows if r[1] == 'canonical')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
