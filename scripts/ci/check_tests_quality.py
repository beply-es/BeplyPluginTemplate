#!/usr/bin/env python3
"""Calidad de los tests de un plugin Beply (BEP-4783 E6, BEP-4784 E5).

Reglas (código · nivel):
  TST10 error  Test que lee el código fuente del plugin (Controller, Model, Lib, Extension, View,
               XMLView, Assets, Mod, Worker, Init.php, Cron.php…) con file_get_contents/file()/
               fopen/SplFileObject/readFileSync/readFile y no está declarado como contrato
               estático. Un test que busca texto en el código no prueba que el programa funcione:
               no cuenta como cobertura. Se declara con `@group static-contract` (PHPUnit, en la
               clase o el método) o `// beply-static-contract: <motivo>` (Playwright/JS); el CI
               de cobertura excluye ese grupo (--exclude-group static-contract).
  TST11 error  La matriz docs/testing/ui-coverage-matrix.json cita como evidencia un test de
               contrato estático (TST10): no vale para la matriz.
  TST12 error  Spec E2E que siembra por código (php por execSync/spawn, SQL directo, API REST de
               escritura) sin `// beply-seed: <motivo>` en la misma línea o en el comentario justo encima. Lo que hace la
               UI se hace por la UI en el test; solo se siembran precondiciones que no son el flujo
               probado (p. ej. una empresa o un cliente), y se dice por qué.
  TST13 aviso  Test PHP que simula usuario o base: stdClass/createMock de User, ->admin = true,
               base de datos falsa. Oculta fallos reales de permisos.
  TST14 error  Flujo de dinero o permisos declarado en la matriz (control con
               "critical": "money"|"permissions") sin al menos un test runtime con base real y
               usuario restringido: runtimeTestIds → Test/…php con `@group restricted-user`.
  TST15 aviso  La matriz no declara qué controles son críticos (ningún "critical").

Uso: python3 check_tests_quality.py --root Plugins/MiPlugin [--json informe.json]
Sale con 1 si hay errores. Solo biblioteca estándar.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

TEST_DIRS = ("Test", "Tests", "tests", "test")
SKIP = {"node_modules", "vendor", "playwright-report", "test-results", "coverage", ".git", "runtime-fixtures"}
SOURCE_RE = re.compile(
    r"""['"`/](?:Controller|Model|Lib|Extension|View|XMLView|Assets|Mod|Worker|Data|Command|CronJob)(?:/|['"`])"""
    r"""|['"`/](?:Init|Cron)\.php['"`]"""
    r"""|\.(?:php|twig|js|vue|xml|css)['"`]"""
)
DATA_RE = re.compile(r"Translation/|facturascripts\.ini|manifest\.json|/docs/|\.beply/|composer\.json|package\.json|fixtures?/", re.I)
READ_RE = re.compile(r"\b(file_get_contents|file|fopen|SplFileObject|readFileSync|readFile|token_get_all)\s*\(")
ITER_RE = re.compile(r"\b(glob|RecursiveDirectoryIterator|scandir|readdirSync|globSync)\s*\(")
STATIC_PHP_RE = re.compile(r"@group\s+static-contract|#\[Group\(\s*['\"]static-contract['\"]\s*\)\]")
STATIC_JS_RE = re.compile(r"beply-static-contract\s*:")
RESTRICTED_RE = re.compile(r"@group\s+restricted-user|#\[Group\(\s*['\"]restricted-user['\"]\s*\)\]")
SEED_RE = re.compile(
    r"\b(?:execSync|execFileSync|spawnSync|exec|execFile|spawn)\s*\(\s*[`'\"](?:[^`'\"]*\b(?:php|psql|mysql|mariadb)\b)"
    r"|\bnew\s+(?:pg\.)?(?:Client|Pool)\s*\("
    r"|\b(?:request|apiContext|api)\.(?:post|put|patch|delete)\s*\(\s*[`'\"][^`'\"]*/api/"
    r"|\bpage\.request\.(?:post|put|patch|delete)\s*\(\s*[`'\"][^`'\"]*/api/"
)
SEED_OK_RE = re.compile(r"beply-seed\s*:\s*\S")
FAKE_RE = re.compile(
    r"new\s+\\?stdClass\b[^;]*;[^\n]*\n?[^\n]*->(?:admin|nick)\b"
    r"|->admin\s*=\s*true\b"
    r"|createMock\(\s*\\?(?:[A-Za-z\\]*\\)?User::class"
    r"|createMock\(\s*\\?(?:[A-Za-z\\]*\\)?DataBase::class"
)


@dataclass
class Finding:
    rule: str
    level: str
    file: str
    line: int | None
    message: str


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def iter_test_files(root: Path):
    for name in TEST_DIRS:
        base = root / name
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in (".php", ".ts", ".js", ".mjs", ".cjs"):
                continue
            if any(part in SKIP for part in path.relative_to(root).parts):
                continue
            yield path


def php_methods(text: str):
    """(nombre, inicio, fin, docblock) de cada método público test* de una clase PHPUnit."""
    out = []
    for match in re.finditer(r"((?:/\*\*(?:(?!\*/).)*\*/\s*)?(?:#\[[^\]]*\]\s*)*)public\s+function\s+(test\w*)\s*\(", text, re.S):
        out.append((match.group(2), match.start(), match.group(1)))
    bounded = []
    for idx, (name, start, doc) in enumerate(out):
        end = out[idx + 1][1] if idx + 1 < len(out) else len(text)
        bounded.append((name, start, end, doc))
    return bounded


def reads_source(chunk: str) -> int | None:
    """Offset de la primera lectura de código fuente del plugin dentro de chunk, o None."""
    for match in READ_RE.finditer(chunk):
        window = chunk[match.start(): match.start() + 300]
        call = window.split(";", 1)[0]
        if DATA_RE.search(call):
            continue
        if SOURCE_RE.search(call):
            return match.start()
        # Lectura de una variable que sale de recorrer carpetas de código (glob, iteradores).
        var = re.search(r"\(\s*(\$\w+|\w+)", call)
        if var:
            name = re.escape(var.group(1))
            before = chunk[:match.start()]
            for it in ITER_RE.finditer(before):
                around = before[it.start(): it.start() + 300]
                if SOURCE_RE.search(around.split(";", 1)[0]) and not DATA_RE.search(around.split(";", 1)[0]):
                    if re.search(name, before[it.start():]):
                        return match.start()
    return None


class Checker:
    def __init__(self, root: Path):
        self.root = root
        self.findings: list[Finding] = []
        self.static_tests: set[str] = set()   # "Test/X.php" y "Test/X.php::testY"
        self.restricted_files: set[str] = set()

    def add(self, rule, level, path, line, message):
        rel = path if isinstance(path, str) else path.relative_to(self.root).as_posix()
        self.findings.append(Finding(rule, level, rel, line, message))

    def check_php_test(self, path: Path, text: str) -> None:
        rel = path.relative_to(self.root).as_posix()
        class_doc = text[: text.find("class ")] if "class " in text else ""
        class_static = bool(STATIC_PHP_RE.search(class_doc))
        if RESTRICTED_RE.search(text):
            self.restricted_files.add(rel)
        methods = php_methods(text)
        if not methods:
            offset = reads_source(text)
            if offset is not None and not class_static:
                self.add("TST10", "error", path, line_of(text, offset),
                         "Lee el código fuente del plugin: márcalo @group static-contract o sustitúyelo por un test de comportamiento")
            return
        flagged = 0
        for name, start, end, doc in methods:
            body = text[start:end]
            offset = reads_source(body)
            # Un helper privado que lee código cuenta para los tests que lo llaman.
            if offset is None:
                for helper in re.finditer(r"\$this->(\w+)\(|self::(\w+)\(", body):
                    hname = helper.group(1) or helper.group(2)
                    hm = re.search(r"function\s+" + re.escape(hname) + r"\s*\(", text)
                    if hm and not hname.startswith("test"):
                        hbody = text[hm.start(): hm.start() + 3000]
                        nxt = re.search(r"\n\s*(?:public|private|protected)\s+(?:static\s+)?function\s", hbody[10:])
                        if nxt:
                            hbody = hbody[: nxt.start() + 10]
                        if reads_source(hbody) is not None:
                            offset = 0
                            break
            if offset is None:
                continue
            is_static = class_static or bool(STATIC_PHP_RE.search(doc))
            if is_static:
                self.static_tests.add(f"{rel}::{name}")
                continue
            flagged += 1
            self.add("TST10", "error", path, line_of(text, start + offset),
                     f"{name}() lee el código fuente: no prueba comportamiento. Márcalo @group static-contract "
                     "(no cuenta como cobertura) o sustitúyelo por un test que ejecute el código")
        if class_static:
            self.static_tests.add(rel)
        for match in FAKE_RE.finditer(text):
            self.add("TST13", "warn", path, line_of(text, match.start()),
                     "Usuario o base simulados: los permisos y transacciones reales no se prueban así")

    def check_js_test(self, path: Path, text: str) -> None:
        rel = path.relative_to(self.root).as_posix()
        offset = reads_source(text)
        if offset is not None:
            if STATIC_JS_RE.search(text):
                self.static_tests.add(rel)
            else:
                self.add("TST10", "error", path, line_of(text, offset),
                         "El test lee el código fuente del plugin: añade `// beply-static-contract: <motivo>` "
                         "(no cuenta para la matriz) o prueba el comportamiento en el navegador")
        if "/e2e/" not in f"/{rel}" and not rel.endswith(".spec.ts") and not rel.endswith(".spec.js"):
            return
        lines = text.splitlines()
        for match in SEED_RE.finditer(text):
            line = line_of(text, match.start())
            # El motivo va en la misma línea o en el bloque de comentarios justo encima.
            context = [lines[line - 1]]
            idx = line - 2
            while idx >= 0 and lines[idx].strip().startswith("//"):
                context.append(lines[idx])
                idx -= 1
            if not SEED_OK_RE.search("\n".join(context)):
                self.add("TST12", "error", path, line,
                         "Siembra por código en un E2E sin `// beply-seed: <motivo>`: lo que hace la UI se hace "
                         "por la UI; solo se siembran precondiciones que no son el flujo probado")

    def check_matrix(self) -> None:
        path = self.root / "docs" / "testing" / "ui-coverage-matrix.json"
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            self.add("TST11", "error", path, None, f"JSON inválido: {exc}")
            return
        critical = 0
        for surface in data.get("surfaces", []) or []:
            for control in surface.get("controls", []) or []:
                cid = control.get("id", "?")
                for test_id in control.get("testIds", []) or []:
                    file_part = str(test_id).split("::", 1)[0]
                    if test_id in self.static_tests or file_part in self.static_tests:
                        self.add("TST11", "error", path, None,
                                 f"{cid}: la evidencia {test_id} es un contrato estático (lee el código), no vale para la matriz")
                kind = control.get("critical")
                if kind in ("money", "permissions"):
                    critical += 1
                    runtime = [str(t) for t in control.get("runtimeTestIds", []) or []]
                    ok = [t for t in runtime if t.split("::", 1)[0] in self.restricted_files]
                    if not ok:
                        self.add("TST14", "error", path, None,
                                 f"{cid} ({kind}): falta un test runtime con base real y usuario restringido "
                                 "(runtimeTestIds → Test/…php con @group restricted-user)")
        if critical == 0:
            self.add("TST15", "warn", path, None,
                     "Ningún control marcado \"critical\": \"money\"|\"permissions\"; decláralos para exigir su test runtime con usuario restringido")

    def run(self) -> list[Finding]:
        for path in iter_test_files(self.root):
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix == ".php":
                self.check_php_test(path, text)
            else:
                self.check_js_test(path, text)
        self.check_matrix()
        return self.findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Calidad de tests (BEP-4783, BEP-4784)")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json")
    parser.add_argument("--max-print", type=int, default=60)
    args = parser.parse_args(argv)
    checker = Checker(Path(args.root).resolve())
    findings = checker.run()
    errors = [f for f in findings if f.level == "error"]
    for f in (errors + [f for f in findings if f.level != "error"])[: args.max_print]:
        kind = "error" if f.level == "error" else "warning"
        loc = f"file={f.file}" + (f",line={f.line}" if f.line else "")
        print(f"::{kind} {loc}::{f.rule} {f.message}")
    by_rule: dict[str, int] = {}
    for f in findings:
        by_rule[f.rule] = by_rule.get(f.rule, 0) + 1
    if args.json:
        Path(args.json).write_text(json.dumps({"summary": by_rule, "staticContracts": sorted(checker.static_tests),
                                               "findings": [asdict(f) for f in findings]}, indent=2, ensure_ascii=False) + "\n",
                                   encoding="utf-8")
    summary = ", ".join(f"{k}={v}" for k, v in sorted(by_rule.items())) or "sin hallazgos"
    print(f"tests: {len(errors)} errores ({summary}); contratos estáticos declarados: {len(checker.static_tests)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
