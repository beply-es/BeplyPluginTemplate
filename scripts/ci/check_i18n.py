#!/usr/bin/env python3
"""Control común de traducciones de un plugin Beply (BEP-4639, auditoría i18n T1-T5, T11).

Reglas (código · nivel):
  I18N10 error  Falta una de las 6 lenguas obligatorias (es_ES ca_ES va_ES gl_ES eu_ES en_EN) o
                no tiene las mismas claves que es_ES.
  I18N11 error  Clave usada en PHP, Twig o XMLView que no existe en Translation/es_ES.json del
                plugin, de sus plugins requeridos (--extra-translations) ni del core 2025.71
                (--core-translations). FacturaScripts pinta la clave en bruto.
  I18N12 error  Literal sin clave donde el core traduce: atributos title/description/label/footer
                de XMLView, $data['title'|'menu'] de getPageData, addView/addButton/addFilter*,
                Tools::log()->*(), trans('…') con texto; texto visible e atributos title/
                placeholder/aria-label/alt en Twig; textos con letras del castellano en JS
                (setToast/alert/confirm/textContent/innerText/innerHTML/title/placeholder).
  I18N13 error  Idioma extra (fuera de los 6) a medias: le faltan claves de es_ES. Decisión
                vigente: solo lenguas de España e inglés; se retira o se completa.
  I18N14 aviso  Texto de otra lengua idéntico al castellano (posible copia sin traducir).

Lista blanca opcional en .beply/i18n-allowlist.json (mismo formato que lint-plugin.py I18N01):
  {"*": ["clave"], "en_EN": ["clave"], "literals": ["Beply", "PDF"], "unknownKeys": ["clave"]}

Uso: python3 check_i18n.py --root Plugins/MiPlugin \
        [--core-translations facturascripts/Core/Translation] [--extra-translations DIR ...] \
        [--json informe.json] [--max-print 40]
Sale con 1 si hay errores. Solo biblioteca estándar.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

REQUIRED_LANGS = ("es_ES", "ca_ES", "va_ES", "gl_ES", "eu_ES", "en_EN")
BASE_LANG = "es_ES"
SKIP_DIRS = {".git", "vendor", "node_modules", "Test", "Tests", "tests", "test", "docs", "Translation",
             "Table", ".github", "scripts", "landing", "dist", "build", "coverage", "playwright-report",
             "test-results", ".beply"}
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
WORD_RE = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñÇçÀÈÌÒÙàèìòùÏï]{2,}")
SPANISH_HINT_RE = re.compile(r"[áéíóúñÁÉÍÓÚÑ¿¡]|\b(?:el|la|los|las|de|del|para|con|sin|no se|guardar|eliminar|"
                             r"borrar|cancelar|aceptar|error|seguro|correctamente|actualizado|guardado)\b", re.I)
BRANDS_RE = re.compile(r"\b(?:Beply|FacturaScripts|Mirakl|Shopify|Verifactu|TicketBAI|Facturae|SII|AEAT|IVA|IRPF|"
                       r"NIF|CIF|IBAN|BIC|SEPA|PDF|CSV|XML|JSON|API|URL|SMTP|IMAP|OCR|TPV|QR|ID|KB|MB|GB|TB)\b")
PLACEHOLDER_RE = re.compile(r"%[A-Za-z0-9_.-]+%|\{[A-Za-z0-9_.-]+\}|%[sdif]|https?://\S+|\S+@\S+")


@dataclass
class Finding:
    rule: str
    level: str
    file: str
    line: int | None
    message: str


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def is_key(value: str) -> bool:
    return bool(KEY_RE.match(value))


def is_literal(value: str, allow: set[str]) -> bool:
    value = value.strip()
    if not value or value in allow or is_key(value):
        return False
    if any(token in value for token in ("{{", "{%", "$", "fa-", "fas ", "far ", "#")):
        return False
    cleaned = BRANDS_RE.sub(" ", PLACEHOLDER_RE.sub(" ", value))
    for item in allow:
        cleaned = cleaned.replace(item, " ")
    return bool(WORD_RE.search(cleaned))


def iter_files(root: Path, suffixes: tuple[str, ...]):
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in suffixes:
            continue
        parts = path.relative_to(root).parts
        if any(part in SKIP_DIRS for part in parts[:-1]):
            continue
        if path.name.endswith(".min.js"):
            continue
        yield path


def load_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def load_allowlist(root: Path) -> dict:
    raw = load_json(root / ".beply" / "i18n-allowlist.json") or {}
    if isinstance(raw, list):
        raw = {"*": raw}
    return raw


class Checker:
    def __init__(self, root: Path, core_dirs: list[Path], extra_dirs: list[Path]):
        self.root = root
        self.findings: list[Finding] = []
        self.allow = load_allowlist(root)
        self.allow_literals = {str(x) for x in self.allow.get("literals", [])}
        self.allow_unknown = {str(x) for x in self.allow.get("unknownKeys", [])}
        self.plugin_keys: set[str] = set()
        self.known_keys: set[str] = set()
        self.core_loaded = False
        for directory in core_dirs + extra_dirs:
            data = load_json(directory / f"{BASE_LANG}.json")
            if data is not None:
                self.known_keys |= set(data)
                if directory in core_dirs:
                    self.core_loaded = True

    def add(self, rule: str, level: str, path: Path | str, line: int | None, message: str) -> None:
        rel = path if isinstance(path, str) else path.relative_to(self.root).as_posix()
        self.findings.append(Finding(rule, level, rel, line, message))

    # --- Translation/ -------------------------------------------------------------------------
    def check_catalogs(self) -> None:
        tdir = self.root / "Translation"
        files = {p.stem: p for p in sorted(tdir.glob("*.json"))} if tdir.is_dir() else {}
        dicts: dict[str, dict] = {}
        for lang, path in files.items():
            data = load_json(path)
            if data is None:
                self.add("I18N10", "error", path, None, "JSON inválido o no es un objeto")
                continue
            dicts[lang] = data
        for lang in REQUIRED_LANGS:
            if lang not in dicts:
                self.add("I18N10", "error", f"Translation/{lang}.json", None, f"Falta {lang}.json (lengua obligatoria)")
        base = dicts.get(BASE_LANG)
        if base is None:
            return
        self.plugin_keys = set(base)
        self.known_keys |= self.plugin_keys
        for lang, data in dicts.items():
            if lang == BASE_LANG:
                continue
            missing = sorted(set(base) - set(data))
            extra = sorted(set(data) - set(base))
            if lang in REQUIRED_LANGS:
                if missing:
                    self.add("I18N10", "error", f"Translation/{lang}.json", None,
                             f"Faltan {len(missing)} claves de es_ES: {', '.join(missing[:8])}")
                if extra:
                    self.add("I18N10", "error", f"Translation/{lang}.json", None,
                             f"{len(extra)} claves que no están en es_ES: {', '.join(extra[:8])}")
            elif missing or extra:
                self.add("I18N13", "error", f"Translation/{lang}.json", None,
                         f"Idioma extra a medias ({len(missing)} claves sin traducir, {len(extra)} sobrantes): "
                         "retíralo (solo lenguas de España e inglés) o complétalo")
            allowed = {str(k) for k in self.allow.get("*", [])} | {str(k) for k in self.allow.get(lang, [])}
            copied = []
            for key, es_value in base.items():
                value = data.get(key)
                if key in allowed or not isinstance(es_value, str) or not isinstance(value, str):
                    continue
                if es_value.strip() == value.strip() and self._significant(es_value):
                    copied.append(key)
            if copied:
                self.add("I18N14", "warn", f"Translation/{lang}.json", None,
                         f"{len(copied)} textos idénticos al castellano (¿copia sin traducir?): {', '.join(copied[:8])}")

    @staticmethod
    def _concatenated(text: str, end: int, operator: str) -> bool:
        """True si la cadena es el prefijo de una clave construida (\'pre-\' . $x, \'pre-\' ~ x)."""
        rest = text[end:end + 40].lstrip()
        return rest.startswith(operator) and not rest.startswith(operator * 3)

    @staticmethod
    def _significant(value: str) -> bool:
        cleaned = BRANDS_RE.sub(" ", PLACEHOLDER_RE.sub(" ", value))
        words = [w for w in WORD_RE.findall(cleaned) if not w.isupper()]
        return any(len(w) >= 4 for w in words)

    # --- usos ---------------------------------------------------------------------------------
    def use_key(self, value: str, path: Path, line: int, where: str) -> None:
        value = value.strip()
        if not value:
            return
        if is_key(value):
            if self.core_loaded and value not in self.known_keys and value not in self.allow_unknown:
                self.add("I18N11", "error", path, line, f"Clave «{value}» ({where}) no existe en el plugin ni en el core")
        elif is_literal(value, self.allow_literals):
            self.add("I18N12", "error", path, line, f"Literal sin clave en {where}: «{value[:60]}»")

    def check_xml(self) -> None:
        attr_re = re.compile(r"\b(title|description|label|footer)\s*=\s*\"([^\"]*)\"")
        for path in iter_files(self.root, (".xml",)):
            rel = path.relative_to(self.root).as_posix()
            if not (rel.startswith("XMLView/") or rel.startswith("Extension/XMLView/")):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            text_nc = re.sub(r"<!--.*?-->", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
            for match in attr_re.finditer(text_nc):
                self.use_key(match.group(2), path, line_of(text, match.start()), f"XMLView {match.group(1)}=")

    PHP_STR = r"(['\"])((?:\\.|(?!\1).)*)\1"
    PHP_PATTERNS = (
        (re.compile(r"(?:Tools::|->)(?:lang\(\)->)?trans\(\s*" + PHP_STR), 2, "trans()"),
        (re.compile(r"Tools::log\([^)]*\)->(?:critical|error|warning|notice|info)\(\s*" + PHP_STR), 2, "Tools::log()"),
        (re.compile(r"\$(?:data|pageData)\[\s*['\"](?:title|menu|submenu)['\"]\s*\]\s*=\s*" + PHP_STR), 2, "getPageData"),
        (re.compile(r"->addView\(\s*[^,]+,\s*[^,]+,\s*" + PHP_STR), 2, "addView"),
        (re.compile(r"->addFilter(?:Select|Checkbox|DatePicker|Autocomplete|Period|Number|SelectWhere)\(\s*[^,]+,\s*" + PHP_STR), 2, "addFilter*"),
        (re.compile(r"->addOrderBy\(\s*[^;]*?\]\s*,\s*" + PHP_STR), 2, "addOrderBy"),
        (re.compile(r"['\"](?:label|title)['\"]\s*=>\s*" + PHP_STR), 2, "addButton/array label"),
    )

    def check_php(self) -> None:
        for path in iter_files(self.root, (".php",)):
            text = path.read_text(encoding="utf-8", errors="replace")
            if not re.search(r"\b(trans|Tools::log|getPageData|addView|addFilter|addButton|addOrderBy)\b", text):
                continue
            # Comentarios fuera para no contar ejemplos de documentación.
            clean = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
            clean = re.sub(r"(?m)^\s*(//|#).*$", lambda m: " " * len(m.group(0)), clean)
            for regex, group, where in self.PHP_PATTERNS:
                for match in regex.finditer(clean):
                    value = match.group(group)
                    if "$" in value or "{" in value or self._concatenated(clean, match.end(), "."):
                        continue
                    if where == "addButton/array label" and not re.search(r"add(Button|Action)|'action'|\"action\"", clean[max(0, match.start() - 400):match.start()]):
                        continue
                    self.use_key(value, path, line_of(text, match.start()), where)

    def check_twig(self) -> None:
        trans_re = re.compile(r"trans\(\s*(['\"])((?:\\.|(?!\1).)*)\1|(['\"])((?:\\.|(?!\3).)*)\3\s*\|\s*trans\b")
        attr_re = re.compile(r"\b(title|placeholder|aria-label|alt)\s*=\s*\"([^\"{]*)\"")
        for path in iter_files(self.root, (".twig",)):
            text = path.read_text(encoding="utf-8", errors="replace")
            for match in trans_re.finditer(text):
                value = match.group(2) if match.group(2) is not None else match.group(4)
                if match.group(2) is not None and self._concatenated(text, match.end(), "~"):
                    continue
                if match.group(4) is not None and re.search(r"~\s*$", text[max(0, match.start() - 20):match.start()]):
                    continue
                self.use_key(value, path, line_of(text, match.start()), "Twig trans")
            blank = lambda m: re.sub(r"[^\n]", " ", m.group(0))  # noqa: E731
            body = re.sub(r"\{#.*?#\}", blank, text, flags=re.S)
            body = re.sub(r"<(script|style)\b.*?</\1>", blank, body, flags=re.S | re.I)
            body = re.sub(r"<!--.*?-->", blank, body, flags=re.S)
            body = re.sub(r"\{%.*?%\}|\{\{.*?\}\}", blank, body, flags=re.S)
            for match in attr_re.finditer(body):
                if is_literal(match.group(2), self.allow_literals):
                    self.add("I18N12", "error", path, line_of(text, match.start()),
                             f"Literal sin clave en Twig {match.group(1)}=: «{match.group(2)[:60]}»")
            for match in re.finditer(r">([^<>]+)<", body):
                chunk = match.group(1).strip()
                chunk = re.sub(r"&[a-z]+;|&#\d+;", " ", chunk).strip()
                if chunk and is_literal(chunk, self.allow_literals):
                    self.add("I18N12", "error", path, line_of(text, match.start()),
                             f"Texto visible sin clave en Twig: «{chunk[:60]}»")

    def check_js(self) -> None:
        sink_re = re.compile(r"(?:setToast|alert|confirm|prompt)\(\s*(['\"`])((?:\\.|(?!\1).)*)\1"
                             r"|\.(?:textContent|innerText|innerHTML|title|placeholder)\s*=\s*(['\"`])((?:\\.|(?!\3).)*)\3")
        for path in iter_files(self.root, (".js", ".vue", ".mjs")):
            text = path.read_text(encoding="utf-8", errors="replace")
            clean = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
            clean = re.sub(r"(?m)^\s*//.*$", lambda m: " " * len(m.group(0)), clean)
            for match in sink_re.finditer(clean):
                value = match.group(2) if match.group(2) is not None else match.group(4)
                plain = re.sub(r"<[^>]+>|\$\{[^}]*\}", " ", value)
                if is_literal(plain, self.allow_literals) and SPANISH_HINT_RE.search(plain):
                    self.add("I18N12", "error", path, line_of(text, match.start()),
                             f"Texto en castellano fijo en JS: «{plain.strip()[:60]}» (usa el catálogo de Translation/)")

    def run(self) -> list[Finding]:
        self.check_catalogs()
        self.check_xml()
        self.check_php()
        self.check_twig()
        self.check_js()
        return self.findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Control común de traducciones (BEP-4639)")
    parser.add_argument("--root", default=".")
    parser.add_argument("--core-translations", action="append", default=[],
                        help="Core/Translation del core 2025.71 (obligatorio para I18N11)")
    parser.add_argument("--extra-translations", action="append", default=[],
                        help="Translation/ de un plugin requerido (repetible)")
    parser.add_argument("--json", help="escribe el informe completo en JSON")
    parser.add_argument("--max-print", type=int, default=60)
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    core = [Path(p).resolve() for p in args.core_translations]
    for directory in core:
        if not (directory / f"{BASE_LANG}.json").is_file():
            print(f"::error::No se encuentra {directory}/{BASE_LANG}.json del core", file=sys.stderr)
            return 2
    checker = Checker(root, core, [Path(p).resolve() for p in args.extra_translations])
    findings = checker.run()
    if not core:
        print("::warning::Sin --core-translations no se comprueban claves inexistentes (I18N11)")
    errors = [f for f in findings if f.level == "error"]
    warns = [f for f in findings if f.level != "error"]
    by_rule: dict[str, int] = {}
    for f in findings:
        by_rule[f.rule] = by_rule.get(f.rule, 0) + 1
    for f in (errors + warns)[: args.max_print]:
        kind = "error" if f.level == "error" else "warning"
        loc = f"file={f.file}" + (f",line={f.line}" if f.line else "")
        print(f"::{kind} {loc}::{f.rule} {f.message}")
    if len(findings) > args.max_print:
        print(f"... y {len(findings) - args.max_print} más (informe completo con --json)")
    if args.json:
        Path(args.json).write_text(json.dumps({"summary": by_rule, "findings": [asdict(f) for f in findings]},
                                              indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary = ", ".join(f"{k}={v}" for k, v in sorted(by_rule.items())) or "sin hallazgos"
    print(f"i18n: {len(errors)} errores, {len(warns)} avisos ({summary})")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
