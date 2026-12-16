#!/usr/bin/env python3
"""Checks de higiene, código y release comunes a los plugins Beply.

Cada subcomando falla (código 1) si el plugin no cumple y, cuando tiene
sentido, admite --fix para dejarlo bien de forma determinista:

  deuda         BEP-4356  cabecera de DEUDA.md calculada y filas con persona y plazo.
  files         BEP-4358  ficheros que no son código, tamaño, nombres de cliente, export-ignore.
  deps          BEP-4359  dependencias de terceros fijadas, manifiesto y actualización programada.
  final         BEP-4374  ninguna clase «final» en Lib/ (rompe los proxies Dinamic\\Lib\\*).
  legacy-tools  BEP-4389  sin restos del proveedor de tools antiguo donde ya hay BeplyToolProvider.
  version       BEP-4390  facturascripts.ini, CHANGELOG y tag coinciden.
  all           todos los anteriores (sin --fix).

Solo usa la biblioteca estándar de Python 3.10+.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

HYGIENE_CONFIG = Path('.beply/hygiene.json')
DEPENDENCIES_MANIFEST = Path('.beply/dependencies.json')

# --------------------------------------------------------------------------- utilidades


@dataclass
class Report:
    check: str
    errors: list[tuple[str, str]] = field(default_factory=list)
    warnings: list[tuple[str, str]] = field(default_factory=list)
    fixed: list[str] = field(default_factory=list)

    def error(self, path: str, message: str) -> None:
        self.errors.append((path, message))

    def warn(self, path: str, message: str) -> None:
        self.warnings.append((path, message))

    def emit(self) -> int:
        gha = os.environ.get('GITHUB_ACTIONS') == 'true'
        for path, message in self.warnings:
            print(f'::warning file={path}::[{self.check}] {message}' if gha else f'AVISO [{self.check}] {path}: {message}')
        for path, message in self.errors:
            print(f'::error file={path}::[{self.check}] {message}' if gha else f'ERROR [{self.check}] {path}: {message}')
        for item in self.fixed:
            print(f'ARREGLADO [{self.check}] {item}')
        status = 'FALLA' if self.errors else 'OK'
        print(f'{status} [{self.check}] {len(self.errors)} errores, {len(self.warnings)} avisos, {len(self.fixed)} arreglos')
        return 1 if self.errors else 0


def load_config(root: Path) -> dict:
    path = root / HYGIENE_CONFIG
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise SystemExit(f'{HYGIENE_CONFIG} debe ser un objeto JSON')
    return data


def tracked_files(root: Path) -> list[str]:
    try:
        out = subprocess.run(['git', '-C', str(root), 'ls-files', '-z'], check=True, capture_output=True).stdout
        files = [p for p in out.decode('utf-8', 'surrogateescape').split('\0') if p]
        return [p for p in files if (root / p).is_file() or (root / p).is_symlink()]
    except (subprocess.CalledProcessError, FileNotFoundError):
        skip = {'.git', 'node_modules', 'vendor'}
        result = []
        for path in root.rglob('*'):
            rel = path.relative_to(root)
            if rel.parts and rel.parts[0] in skip:
                continue
            if path.is_file():
                result.append(rel.as_posix())
        return result


def git(root: Path, *args: str) -> str | None:
    try:
        return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True, text=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def read_ini(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    path = root / 'facturascripts.ini'
    if not path.exists():
        return result
    for line in path.read_text(encoding='utf-8').splitlines():
        match = re.match(r'^\s*([A-Za-z0-9_]+)\s*=\s*(.*?)\s*$', line)
        if match:
            result[match.group(1)] = match.group(2).strip('"\'')
    return result


VERSION_RE = re.compile(r'^(0|[1-9][0-9]*)\.([0-9]+)$')


def version_tuple(text: str) -> tuple[int, int] | None:
    match = VERSION_RE.match(text.strip())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def fs_float(text: str) -> str:
    """Cómo lee FacturaScripts la versión del ini: (float), así que 14.10 es 14.1."""
    return str(float(text))


def next_version(version: tuple[int, int]) -> tuple[int, int]:
    major, minor = version
    return (major + 1, 0) if minor >= 9 else (major, minor + 1)


def fmt_version(version: tuple[int, int]) -> str:
    return f'{version[0]}.{version[1]}'


# --------------------------------------------------------------------------- deuda (BEP-4356)

DEFAULT_PEOPLE = ['Tono', 'Saúl', 'Saul', 'Natalia']
AGENT_WORDS = re.compile(r'\b(codex|claude|gemini|opencode|agente|agent|bot|ia|ai|coord-[a-z-]+)\b', re.IGNORECASE)
PAID_RE = re.compile(r'^\s*(pagad[ao]|hech[ao]|cerrad[ao]|retirad[ao]|resuelt[ao]|no aplica|descartad[ao])', re.IGNORECASE)
DATE_RE = re.compile(r'\b(20[0-9]{2})-([01][0-9])-([0-3][0-9])\b')
DATE_ES_RE = re.compile(r'\b([0-3]?[0-9])-([01]?[0-9])-(20[0-9]{2})\b')
PLAZO_VERSION_RE = re.compile(r'(?<![\d.])v?((?:0|[1-9][0-9]*)\.[0-9]+)(?![\d.])')
NEXT_VERSION_RE = re.compile(r'^\s*(la\s+)?siguiente\s+versi[oó]n\s*$', re.IGNORECASE)
HEADER_RE = re.compile(r'^\*\*Pendientes:.*$', re.MULTILINE)
HEADER_MARK = '<!-- Cabecera generada por scripts/ci/plugin_hygiene.py deuda --fix; no editar a mano. -->'


@dataclass
class DebtRow:
    line_no: int
    raw: str
    cells: dict[str, str]

    @property
    def id(self) -> str:
        return self.cells.get('id', '?')


def split_row(line: str) -> list[str]:
    body = line.strip()
    if body.startswith('|'):
        body = body[1:]
    if body.endswith('|'):
        body = body[:-1]
    return [cell.strip() for cell in re.split(r'(?<!\\)\|', body)]


def normalize_header(cell: str) -> str:
    text = cell.lower()
    if text == 'id':
        return 'id'
    if text.startswith('responsable') or text.startswith('decidió') or text.startswith('decidio'):
        return 'owner'
    if text.startswith('fecha'):
        return 'since'
    if text.startswith('plazo'):
        return 'due'
    if text.startswith('estado'):
        return 'status'
    return text


def parse_debt_table(text: str) -> tuple[list[DebtRow], str | None]:
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if not line.strip().startswith('|'):
            continue
        headers = [normalize_header(c) for c in split_row(line)]
        if 'id' not in headers:
            continue
        missing = {'owner', 'due', 'status'} - set(headers)
        if missing:
            return [], f'la tabla de deuda no tiene las columnas {sorted(missing)} (Responsable/Decidió, Plazo, Estado)'
        rows = []
        for offset, row_line in enumerate(lines[index + 2:], start=index + 2):
            if not row_line.strip().startswith('|'):
                break
            cells = split_row(row_line)
            rows.append(DebtRow(offset + 1, row_line, dict(zip(headers, cells))))
        return rows, None
    return [], None


def parse_since_version(text: str) -> tuple[int, int] | None:
    for match in PLAZO_VERSION_RE.finditer(DATE_RE.sub(' ', text)):
        version = version_tuple(match.group(1))
        if version:
            return version
    return None


def parse_due(text: str, since: tuple[int, int] | None) -> tuple[str, object] | None:
    """Devuelve ('version', (x, y)) o ('date', date) o None si el plazo no es comprobable."""
    date = DATE_RE.search(text)
    if date:
        return 'date', dt.date(int(date.group(1)), int(date.group(2)), int(date.group(3)))
    date_es = DATE_ES_RE.search(text)
    if date_es:
        return 'date', dt.date(int(date_es.group(3)), int(date_es.group(2)), int(date_es.group(1)))
    match = PLAZO_VERSION_RE.search(text)
    if match and version_tuple(match.group(1)):
        return 'version', version_tuple(match.group(1))
    if NEXT_VERSION_RE.match(text) and since:
        return 'version', next_version(since)
    return None


def owner_problem(owner: str, people: list[str]) -> str | None:
    stripped = owner.strip()
    if not stripped or stripped in {'-', '—', '<Nombre>'}:
        return 'sin responsable'
    starts_with_person = any(re.match(rf'^{re.escape(p)}\b', stripped, re.IGNORECASE) for p in people)
    if not starts_with_person:
        if AGENT_WORDS.search(stripped):
            return f'responsable «{stripped}» es un agente o un rol, no una persona'
        return f'responsable «{stripped}» no es una persona conocida ({", ".join(people)}); añádela en .beply/hygiene.json people'
    return None


def check_deuda(root: Path, fix: bool, today: dt.date | None = None) -> Report:
    report = Report('deuda')
    path = root / 'DEUDA.md'
    if not path.exists():
        return report
    config = load_config(root)
    people = list(config.get('people') or DEFAULT_PEOPLE)
    today = today or dt.date.today()
    current = version_tuple(read_ini(root).get('version', ''))
    tags = set((git(root, 'tag', '--list', 'v*') or '').split())
    text = path.read_text(encoding='utf-8')
    rows, problem = parse_debt_table(text)
    if problem:
        report.error('DEUDA.md', problem)
        return report

    pending: list[str] = []
    overdue: list[str] = []
    undated: list[str] = []
    fixes: list[tuple[str, str]] = []
    for row in rows:
        status = row.cells.get('status', '')
        if PAID_RE.match(status):
            continue
        pending.append(row.id)
        where = f'DEUDA.md:{row.line_no}'
        issue = owner_problem(row.cells.get('owner', ''), people)
        if issue:
            report.error(where, f'{row.id}: {issue}')
        since = parse_since_version(row.cells.get('since', ''))
        due_text = row.cells.get('due', '')
        due = parse_due(due_text, since)
        if due is None:
            undated.append(row.id)
            report.error(where, f'{row.id}: plazo «{due_text}» sin versión X.Y ni fecha AAAA-MM-DD')
            continue
        if due[0] == 'version' and NEXT_VERSION_RE.match(due_text):
            fixes.append((row.raw, row.raw.replace(due_text, f'{fmt_version(due[1])} (siguiente versión)', 1)))
        is_overdue = False
        label = ''
        if due[0] == 'version' and current:
            due_version = due[1]
            label = f'vencía en {fmt_version(due_version)}'
            is_overdue = due_version < current or (due_version == current and f'v{fmt_version(current)}' in tags)
        elif due[0] == 'date':
            label = f'vencía el {due[1].isoformat()}'
            is_overdue = due[1] < today
        if is_overdue:
            overdue.append(f'{row.id}, {label}')

    parts = [f'**Pendientes: {len(pending)}**']
    parts.append(f'Vencidas: {len(overdue)}' + (f' ({"; ".join(overdue)})' if overdue else ''))
    if undated:
        parts.append(f'Sin plazo comprobable: {len(undated)} ({", ".join(undated)})')
    parts.append(f'Calculado para la versión {fmt_version(current) if current else "?"}')
    header = ' · '.join(parts)

    match = HEADER_RE.search(text)
    current_header = match.group(0) if match else None
    has_mark = HEADER_MARK in text
    if current_header == header and has_mark and not fixes:
        return report
    if not fix:
        if current_header != header:
            report.error('DEUDA.md', f'cabecera desfasada. Esperada: «{header}». Actual: «{current_header}». Ejecuta: python3 scripts/ci/plugin_hygiene.py deuda --fix')
        elif not has_mark:
            report.error('DEUDA.md', 'falta la marca de cabecera generada; ejecuta deuda --fix')
        for old, new in fixes:
            report.error('DEUDA.md', 'plazo «Siguiente versión» sin número; deuda --fix lo convierte en la versión concreta')
        return report
    for old, new in fixes:
        text = text.replace(old, new, 1)
        report.fixed.append(f'plazo concreto: {new.strip()[:80]}')
    block = f'{HEADER_MARK}\n{header}'
    if match:
        start = match.start()
        before = text[:start]
        if before.rstrip('\n').endswith(HEADER_MARK):
            before = before.rstrip('\n')[: -len(HEADER_MARK)].rstrip('\n') + '\n\n'
        text = before + block + text[match.end():]
    else:
        table = re.search(r'^\|\s*ID\s*\|', text, re.MULTILINE)
        insert_at = table.start() if table else len(text)
        text = text[:insert_at] + block + '\n\n' + text[insert_at:]
    path.write_text(text, encoding='utf-8')
    report.fixed.append(f'cabecera: {header}')
    return report


# --------------------------------------------------------------------------- files (BEP-4358)

FORBIDDEN_EXTENSIONS = {
    'zip', 'tar', 'gz', 'tgz', 'bz2', 'xz', '7z', 'rar', 'sql', 'dump', 'bak', 'orig', 'rej', 'swp', 'tmp',
    'doc', 'docx', 'odt', 'ods', 'odp', 'xls', 'xlsx', 'ppt', 'pptx', 'pages', 'numbers', 'key',
    'mp4', 'mov', 'webm', 'mkv', 'avi', 'm4v', 'mp3', 'wav', 'ogg', 'flac',
    'psd', 'ai', 'sketch', 'fig', 'sqlite', 'sqlite3', 'db', 'log', 'har', 'trace', 'php_', 'old',
}
FORBIDDEN_NAME_PATTERNS = [
    '*_copia', '*_copia.*', '*_copia[0-9]*', '*-copia.*', 'copia de *', '* - copia*', '*(copia)*', 'copy of *', '* - copy*',
    '*.php_*', '*.php.bak', '*.php.old', '*~', '.ds_store', 'thumbs.db',
]
FORBIDDEN_DIR_PARTS = {'node_modules', 'test-results', 'playwright-report', 'coverage-html', '__pycache__', '.playwright-mcp'}
IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'tif', 'tiff'}
DEFAULT_MAX_FILE_BYTES = 1024 * 1024
DEFAULT_MAX_DOCS_IMAGE_BYTES = 5 * 1024 * 1024
EXPORT_IGNORE = ['/.github', '/docs', '/Test', '/Tests', '/tests', '/scripts', '/landing', '/AGENTS.md', '/CLAUDE.md', '/DEUDA.md']
TEXT_SCAN_MAX = 2 * 1024 * 1024


def allowed(path: str, allow: list[dict]) -> dict | None:
    for entry in allow:
        if fnmatch.fnmatch(path, str(entry.get('path', ''))):
            return entry
    return None


def load_client_denylist(source: str | None) -> list[str] | None:
    if not source:
        return None
    candidate = Path(source)
    text = candidate.read_text(encoding='utf-8') if candidate.exists() else source
    names = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith('#') and len(line) >= 4:
            names.append(line.lower())
    return names


def check_files(root: Path, fix: bool, client_denylist: list[str] | None, require_denylist: bool) -> Report:
    report = Report('files')
    config = load_config(root).get('files', {})
    allow = list(config.get('allow') or [])
    for entry in allow:
        if not str(entry.get('reason', '')).strip():
            report.error(str(HYGIENE_CONFIG), f'la excepción {entry.get("path")} no tiene motivo (reason)')
    max_bytes = int(config.get('maxFileBytes') or DEFAULT_MAX_FILE_BYTES)
    max_docs_images = int(config.get('maxDocsImageBytes') or DEFAULT_MAX_DOCS_IMAGE_BYTES)
    files = tracked_files(root)
    docs_image_bytes = 0
    for rel in files:
        full = root / rel
        name = Path(rel).name
        ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
        exception = allowed(rel, allow)
        parts = set(Path(rel).parts[:-1])
        if parts & FORBIDDEN_DIR_PARTS and not exception:
            report.error(rel, f'carpeta generada versionada ({", ".join(sorted(parts & FORBIDDEN_DIR_PARTS))})')
            continue
        if ext in FORBIDDEN_EXTENSIONS and not exception:
            report.error(rel, f'extensión .{ext} prohibida en el repo (vídeos y medios a S3 RustFS, documentos fuera del plugin)')
            continue
        if 'no_copia' not in name.lower() and any(fnmatch.fnmatch(name.lower(), pattern.lower()) for pattern in FORBIDDEN_NAME_PATTERNS) and not exception:
            report.error(rel, 'copia o fichero temporal versionado')
            continue
        try:
            size = full.stat().st_size
        except OSError:
            continue
        if size > max_bytes and not exception:
            report.error(rel, f'{size // 1024} KiB supera el máximo de {max_bytes // 1024} KiB por fichero')
        if ext in IMAGE_EXTENSIONS and rel.startswith('docs/') and not exception:
            docs_image_bytes += size
    if docs_image_bytes > max_docs_images:
        report.error('docs/', f'{docs_image_bytes // (1024 * 1024)} MiB de imágenes en docs/ (máximo {max_docs_images // (1024 * 1024)} MiB): las capturas y evidencias van a S3 RustFS')

    if client_denylist is None:
        if require_denylist:
            report.error('.', 'no se ha recibido la lista de nombres de cliente (secreto BEPLY_CLIENT_DENYLIST); el check no puede ir en verde sin ejecutarse')
        else:
            report.warn('.', 'comprobación de nombres de cliente NO ejecutada (sin lista)')
    elif client_denylist:
        patterns = [(n, re.compile(rf'(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])')) for n in client_denylist]
        for rel in files:
            full = root / rel
            try:
                if full.stat().st_size > TEXT_SCAN_MAX:
                    continue
                content = full.read_bytes()
            except OSError:
                continue
            if b'\0' in content[:4096]:
                continue
            lowered = content.decode('utf-8', 'ignore').lower()
            haystack = rel.lower() + '\n' + lowered
            for index, (_name, pattern) in enumerate(patterns):
                if pattern.search(haystack) and not allowed(rel, allow):
                    # No se imprime el nombre: el log de CI es visible.
                    report.error(rel, f'contiene un nombre de cliente de la lista (entrada #{index + 1})')
                    break

    attributes = root / '.gitattributes'
    existing = attributes.read_text(encoding='utf-8') if attributes.exists() else ''
    present = {line.split()[0] for line in existing.splitlines() if 'export-ignore' in line.split()[1:]}
    missing = [entry for entry in EXPORT_IGNORE if entry not in present]
    if missing:
        if fix:
            block = ''.join(f'{entry} export-ignore\n' for entry in missing)
            prefix = existing if existing.endswith('\n') or not existing else existing + '\n'
            header = '' if '# Fuera de la release' in existing else '# Fuera de la release (BEP-4358): no van en git archive ni en el ZIP del plugin\n'
            attributes.write_text(prefix + header + block, encoding='utf-8')
            report.fixed.append(f'.gitattributes export-ignore: {", ".join(missing)}')
        else:
            report.error('.gitattributes', f'faltan export-ignore para {", ".join(missing)}; ejecuta files --fix')
    return report


# --------------------------------------------------------------------------- deps (BEP-4359)

EXACT_RE = re.compile(r'^v?\d+(\.\d+){1,3}$')
PRERELEASE_RE = re.compile(r'(dev|alpha|beta|rc|snapshot|nightly|pre)', re.IGNORECASE)
VENDORED_RE = re.compile(r'(\.min\.(js|css)$|(^|/)(vendor|vendors|lib|libs|third[-_]?party)/.+\.(js|css|mjs|wasm)$)', re.IGNORECASE)


def check_deps(root: Path, fix: bool) -> Report:
    report = Report('deps')
    files = tracked_files(root)

    composer = root / 'composer.json'
    if composer.exists():
        data = json.loads(composer.read_text(encoding='utf-8'))
        for name, constraint in (data.get('require') or {}).items():
            if name == 'php' or name.startswith('ext-') or name.startswith('lib-'):
                continue
            if not EXACT_RE.match(str(constraint)):
                report.error('composer.json', f'{name} «{constraint}» no está fijada a una versión exacta')
            elif PRERELEASE_RE.search(str(constraint)):
                report.error('composer.json', f'{name} {constraint} es una versión de desarrollo')
        if data.get('require') and not (root / 'composer.lock').exists() and 'vendor/autoload.php' not in files:
            report.warn('composer.json', 'sin composer.lock: la release no es reproducible')

    for package_json in ['package.json']:
        path = root / package_json
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding='utf-8'))
        for name, constraint in (data.get('dependencies') or {}).items():
            if not EXACT_RE.match(str(constraint)):
                report.error(package_json, f'{name} «{constraint}» no está fijada a una versión exacta')

    for rel in files:
        name = Path(rel).name
        if name.startswith('Dockerfile'):
            for number, line in enumerate((root / rel).read_text(encoding='utf-8', errors='ignore').splitlines(), 1):
                match = re.match(r'^\s*FROM\s+(\S+)', line, re.IGNORECASE)
                if match:
                    image = match.group(1)
                    if image.lower() == 'scratch' or image.startswith('$'):
                        continue
                    tag = image.split('@', 1)[0].rsplit(':', 1)
                    if '@sha256:' not in image and (len(tag) == 1 or '/' in tag[-1] or tag[-1] == 'latest'):
                        report.error(f'{rel}:{number}', f'imagen {image} sin versión fijada')
        if re.match(r'^requirements.*\.txt$', name):
            for number, line in enumerate((root / rel).read_text(encoding='utf-8', errors='ignore').splitlines(), 1):
                spec = line.split('#', 1)[0].strip()
                if spec and not spec.startswith('-') and '==' not in spec:
                    report.error(f'{rel}:{number}', f'«{spec}» sin versión exacta (==)')

    manifest_path = root / DEPENDENCIES_MANIFEST
    entries: list[dict] = []
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        entries = list(manifest.get('dependencies') or [])
        for entry in entries:
            label = entry.get('name') or '?'
            version = str(entry.get('version') or '')
            if not version:
                report.error(str(DEPENDENCIES_MANIFEST), f'{label}: sin versión')
            if PRERELEASE_RE.search(version) and not str(entry.get('reason') or '').strip():
                report.error(str(DEPENDENCIES_MANIFEST), f'{label} {version}: versión de desarrollo sin motivo escrito (reason)')
            latest = entry.get('latestMajor')
            major = re.match(r'^v?(\d+)', version)
            if latest is not None and major and int(latest) > int(major.group(1)) and not str(entry.get('reason') or '').strip():
                report.error(str(DEPENDENCIES_MANIFEST), f'{label} {version}: se queda una mayor atrás ({latest}) sin motivo escrito (reason)')
            if not entry.get('path') and entry.get('ecosystem') == 'vendored':
                report.error(str(DEPENDENCIES_MANIFEST), f'{label}: librería vendorizada sin path')
    declared_paths = [str(entry.get('path')) for entry in entries if entry.get('path')]
    for rel in files:
        if rel.startswith(('Test/', 'Tests/', 'tests/', 'docs/', 'scripts/', '.github/')):
            continue
        if VENDORED_RE.search(rel) and not any(rel == p or rel.startswith(p.rstrip('/') + '/') for p in declared_paths):
            report.error(rel, f'librería de terceros sin declarar en {DEPENDENCIES_MANIFEST} (name, version, path, source)')

    dependabot = root / '.github/dependabot.yml'
    if not dependabot.exists():
        report.error('.github/dependabot.yml', 'falta la actualización programada de dependencias (la plantilla la crea al sincronizar)')
    return report


# --------------------------------------------------------------------------- final (BEP-4374)

FINAL_CLASS_RE = re.compile(r'^(\s*)final\s+((?:readonly\s+)?class\s+)', re.MULTILINE)


def check_final(root: Path, fix: bool) -> Report:
    report = Report('final')
    lib = root / 'Lib'
    if not lib.is_dir():
        return report
    for path in sorted(lib.rglob('*.php')):
        source = path.read_text(encoding='utf-8')
        rel = path.relative_to(root).as_posix()
        if not FINAL_CLASS_RE.search(source):
            continue
        if fix:
            path.write_text(FINAL_CLASS_RE.sub(r'\1\2', source), encoding='utf-8')
            report.fixed.append(rel)
        else:
            line = source[: FINAL_CLASS_RE.search(source).start()].count('\n') + 1
            report.error(f'{rel}:{line}', 'clase final en Lib/: rompe el proxy Dinamic\\Lib\\* que FacturaScripts genera (DIN01); ejecuta final --fix')
    return report


# --------------------------------------------------------------------------- legacy-tools (BEP-4389)

LEGACY_PROVIDER = 'Lib/BeplyAgentToolProvider.php'
MODERN_PROVIDER = 'Lib/BeplyToolProvider.php'
TOOLS_MANIFEST = 'Tools/manifest.json'
CLASS_REF_RE = re.compile(r'\b([A-Z][A-Za-z0-9_]*(?:ToolsManifest|ToolExecutor))\b')


def manifest_is_empty(root: Path) -> bool:
    path = root / TOOLS_MANIFEST
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except json.JSONDecodeError:
        return False
    return all(not data.get(key) for key in ('tools', 'toolPacks', 'runtimeTools', 'resources', 'coreOverrides'))


def legacy_set(root: Path) -> tuple[list[str], list[str], list[str]]:
    """Ficheros del canal antiguo que se borran, referencias que lo impiden y tests que hay que editar."""
    provider = root / LEGACY_PROVIDER
    if not provider.exists():
        return [], [], []
    candidates = {LEGACY_PROVIDER}
    source = provider.read_text(encoding='utf-8')
    for name in set(CLASS_REF_RE.findall(source)):
        rel = f'Lib/{name}.php'
        if (root / rel).exists():
            candidates.add(rel)
    if manifest_is_empty(root):
        candidates.add(TOOLS_MANIFEST)
    class_names = {Path(c).stem for c in candidates if c.endswith('.php')}
    tests = []
    test_edits = []
    blockers = []
    for rel in tracked_files(root):
        if rel in candidates or not rel.endswith('.php'):
            continue
        text = (root / rel).read_text(encoding='utf-8', errors='ignore')
        hits = {name for name in class_names if re.search(rf'\b{re.escape(name)}\b', text)}
        legacy_paths = [c for c in candidates if c in text]
        is_test = rel.startswith(('Test/', 'Tests/'))
        if not hits and not (is_test and legacy_paths):
            continue
        if not is_test:
            blockers.append(f'{rel} usa {", ".join(sorted(hits))}')
            continue
        stem = Path(rel).stem
        if any(name in stem for name in class_names) or 'AgentToolProvider' in stem or stem.startswith('TemplateManifest'):
            tests.append(rel)
        else:
            test_edits.append(f'{rel} (cita {", ".join(sorted(hits | set(legacy_paths)))})')
    return sorted(candidates) + sorted(tests), blockers, test_edits


OWN_FILES = {
    'scripts/ci/plugin_hygiene.py', 'scripts/ci/test_plugin_hygiene.py', 'scripts/ci/check_release_fails_closed.py',
    'scripts/ci/test_check_release_fails_closed.py', 'scripts/template/apply_hygiene.py',
}


def dangling_legacy_refs(root: Path) -> list[str]:
    """Código propio del plugin que sigue citando el canal antiguo cuando ya no existe."""
    sync = root / '.beply/template-sync.json'
    synced: set[str] = set()
    if sync.exists():
        try:
            synced = set(json.loads(sync.read_text(encoding='utf-8')).get('overwrite') or [])
        except json.JSONDecodeError:
            synced = set()
    hits = []
    for rel in tracked_files(root):
        if rel in synced or rel in OWN_FILES or rel.startswith(('docs/', '.beply/')) or rel.endswith(('.md', '.txt')):
            continue
        if not rel.endswith(('.php', '.mjs', '.js', '.ts', '.py', '.json', '.yml', '.yaml', '.xml', '.sh')):
            continue
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding='utf-8', errors='ignore')
        if 'BeplyAgentToolProvider' in text or (TOOLS_MANIFEST in text and not (root / TOOLS_MANIFEST).exists()):
            hits.append(rel)
    return hits


def check_legacy_tools(root: Path, fix: bool) -> Report:
    report = Report('legacy-tools')
    if (root / MODERN_PROVIDER).exists() and not (root / LEGACY_PROVIDER).exists():
        for rel in dangling_legacy_refs(root):
            report.error(rel, 'cita el canal de tools antiguo, que ya no existe: quita la referencia')
        return report
    if not (root / MODERN_PROVIDER).exists():
        if (root / LEGACY_PROVIDER).exists():
            report.warn(LEGACY_PROVIDER, 'proveedor antiguo sin BeplyToolProvider: migrar a beply.tools/v1 antes de borrarlo')
        return report
    removable, blockers, test_edits = legacy_set(root)
    if blockers:
        # El canal antiguo sigue vivo (el proveedor nuevo delega en él): no es un resto,
        # es una migración pendiente que se hace a mano en las olas 1-2.
        for blocker in blockers:
            report.warn(blocker.split(' ', 1)[0], f'canal de tools antiguo aún en uso, migración manual pendiente: {blocker}')
        return report
    for edit in test_edits:
        report.error(edit.split(' ', 1)[0], f'test que cita el canal antiguo: quita esas referencias a mano ({edit})')
    if not removable:
        return report
    if fix:
        for rel in removable:
            (root / rel).unlink()
            report.fixed.append(f'borrado {rel}')
        tools_dir = root / 'Tools'
        if tools_dir.is_dir() and not (root / TOOLS_MANIFEST).exists():
            readme = tools_dir / 'README.md'
            if readme.exists() and 'BeplyAgentToolProvider' in readme.read_text(encoding='utf-8'):
                readme.unlink()
                report.fixed.append('borrado Tools/README.md (describía el canal antiguo)')
            if tools_dir.exists() and not any(tools_dir.iterdir()):
                tools_dir.rmdir()
    else:
        for rel in removable:
            report.error(rel, 'resto del canal de tools antiguo (ya existe Lib/BeplyToolProvider.php); ejecuta legacy-tools --fix')
    return report


# --------------------------------------------------------------------------- version (BEP-4390)

CHANGELOG_HEADING_RE = re.compile(r'^#{2,3}\s*\[?v?((?:0|[1-9][0-9]*)\.[0-9]+)\]?(?:\s|$|[-—–:(])', re.MULTILINE)
UNRELEASED_RE = re.compile(r'^##\s*\[?(unreleased|sin publicar|no publicad[ao])\]?', re.IGNORECASE | re.MULTILINE)
CODE_PREFIXES_IGNORED = ('docs/', 'Test/', 'Tests/', 'tests/', '.github/', 'scripts/', 'landing/', '.beply/', '.gitignore', '.gitattributes', '.editorconfig')


def changelog_versions(text: str) -> list[str]:
    return [match.group(1) for match in CHANGELOG_HEADING_RE.finditer(text)]


def changelog_section(text: str, version: str) -> str | None:
    for match in CHANGELOG_HEADING_RE.finditer(text):
        if match.group(1) == version:
            rest = text[match.end():]
            nxt = re.search(r'^#{2,3}\s', rest, re.MULTILINE)
            return rest[: nxt.start()] if nxt else rest
    return None


def check_version(root: Path, release_tag: str | None, since_tag: str | None, require_annotated: bool) -> Report:
    report = Report('version')
    raw = read_ini(root).get('version', '')
    current = version_tuple(raw)
    if not current:
        report.error('facturascripts.ini', f'version «{raw}» no tiene el formato X.Y')
        return report
    as_float = fs_float(raw)
    if as_float != raw:
        report.error('facturascripts.ini', f'FacturaScripts lee la versión como número: «{raw}» se lee {as_float}. Usa un solo decimal (después de X.9 va X+1.0)')
    elif current[1] > 9 and str((load_config(root).get('twoDecimalVersion') or {}).get('reason') or '').strip():
        report.warn('facturascripts.ini', f'versión «{raw}» con dos decimales, excepción con motivo en {HYGIENE_CONFIG}')
    elif current[1] > 9:
        report.error('facturascripts.ini', f'versión «{raw}» con dos decimales: FacturaScripts la compara como número ({raw} < {current[0]}.{str(current[1])[0]}+1) y el catálogo como X.Y; usa un solo decimal (después de X.9 va X+1.0)')

    changelog_path = root / 'CHANGELOG.md'
    if not changelog_path.exists():
        report.error('CHANGELOG.md', 'falta el CHANGELOG')
        return report
    changelog = changelog_path.read_text(encoding='utf-8')
    versions = changelog_versions(changelog)
    if not versions:
        report.error('CHANGELOG.md', 'no hay ninguna sección de versión (## X.Y o ## vX.Y)')
        return report
    if versions[0] != raw:
        report.error('CHANGELOG.md', f'la primera versión del CHANGELOG es {versions[0]} y facturascripts.ini dice {raw}')
    section = changelog_section(changelog, raw)
    if section is not None and not re.search(r'\S', section):
        report.error('CHANGELOG.md', f'la sección {raw} está vacía')
    first_heading = CHANGELOG_HEADING_RE.search(changelog)
    unreleased = UNRELEASED_RE.search(changelog)
    if unreleased and first_heading and unreleased.start() > first_heading.start():
        report.error(f'CHANGELOG.md:{changelog[: unreleased.start()].count(chr(10)) + 1}', 'sección «Unreleased» intercalada entre versiones publicadas')
    seen = set()
    for version in versions:
        if version in seen:
            report.error('CHANGELOG.md', f'la versión {version} aparece dos veces')
        seen.add(version)

    tag_list = [t for t in (git(root, 'tag', '--list', 'v*') or '').split() if version_tuple(t[1:])]
    since = version_tuple(since_tag[1:]) if since_tag and since_tag.startswith('v') else None
    # En la release solo se exige el historial completo si el plugin fija desde qué tag
    # (changelogSinceTag); el workflow Hygiene lo exige siempre en main y en los PR.
    for tag in ([] if release_tag and not since else tag_list):
        version = tag[1:]
        if since and version_tuple(version) < since:
            continue
        if version not in seen and tag != release_tag:
            report.error('CHANGELOG.md', f'el tag {tag} no tiene sección en el CHANGELOG')
    published = sorted((version_tuple(t[1:]) for t in tag_list if t != release_tag), reverse=True)
    latest = published[0] if published else None

    if release_tag:
        if release_tag != f'v{raw}':
            report.error('facturascripts.ini', f'el tag {release_tag} no coincide con la versión del ini (v{raw})')
        if latest and current <= latest:
            report.error('facturascripts.ini', f'la versión {raw} no es mayor que la última publicada {fmt_version(latest)}')
        kind = git(root, 'cat-file', '-t', f'refs/tags/{release_tag}')
        if require_annotated and kind != 'tag':
            report.error(release_tag, 'la release exige un tag anotado (git tag -a --cleanup=verbatim)')
        deuda = root / 'DEUDA.md'
        if deuda.exists() and kind == 'tag':
            rows, _ = parse_debt_table(deuda.read_text(encoding='utf-8'))
            pending = [r.id for r in rows if not PAID_RE.match(r.cells.get('status', ''))]
            message = git(root, 'tag', '-l', '--format=%(contents)', release_tag) or ''
            missing = [debt for debt in pending if debt not in message]
            if missing:
                report.error(release_tag, f'el mensaje del tag no declara la deuda pendiente {", ".join(missing)}')
    else:
        tag = f'v{raw}'
        if tag in tag_list:
            changed = git(root, 'diff', '--name-only', f'{tag}..HEAD') or ''
            code = [p for p in changed.splitlines() if p and not p.startswith(CODE_PREFIXES_IGNORED) and not p.endswith('.md')]
            if code:
                report.error('facturascripts.ini', f'{tag} ya está publicado y hay {len(code)} cambios de código después (p. ej. {code[0]}): sube la versión y añade su sección al CHANGELOG')
        elif latest and current <= latest:
            report.error('facturascripts.ini', f'la versión {raw} no es mayor que la última publicada {fmt_version(latest)}')
    return report


# --------------------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('check', choices=['deuda', 'files', 'deps', 'final', 'legacy-tools', 'version', 'all'])
    parser.add_argument('--root', default='.', help='raíz del plugin')
    parser.add_argument('--fix', action='store_true', help='arregla lo que se puede arreglar de forma determinista')
    parser.add_argument('--client-denylist', help='fichero (o texto) con un nombre de cliente por línea; por defecto $BEPLY_CLIENT_DENYLIST')
    parser.add_argument('--require-client-denylist', action='store_true', help='falla si no hay lista de nombres de cliente')
    parser.add_argument('--release-tag', help='tag que se publica (modo release)')
    parser.add_argument('--since-tag', help='solo exige CHANGELOG para tags desde este (p. ej. v5.0)')
    parser.add_argument('--require-annotated-tag', action='store_true', help='la release exige tag anotado')
    parser.add_argument('--today', help='fecha de referencia AAAA-MM-DD (tests)')
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if not (root / 'facturascripts.ini').exists():
        print(f'ERROR: {root} no es un plugin (falta facturascripts.ini)')
        return 2
    today = dt.date.fromisoformat(args.today) if args.today else None
    denylist = load_client_denylist(args.client_denylist or os.environ.get('BEPLY_CLIENT_DENYLIST'))
    config = load_config(root)
    since_tag = args.since_tag or config.get('changelogSinceTag')
    checks = ['deuda', 'files', 'deps', 'final', 'legacy-tools', 'version'] if args.check == 'all' else [args.check]
    if args.check == 'all' and args.fix:
        parser.error('all no admite --fix: arregla cada check por separado y revisa el diff')
    status = 0
    for check in checks:
        if check == 'deuda':
            report = check_deuda(root, args.fix, today)
        elif check == 'files':
            report = check_files(root, args.fix, denylist, args.require_client_denylist)
        elif check == 'deps':
            report = check_deps(root, args.fix)
        elif check == 'final':
            report = check_final(root, args.fix)
        elif check == 'legacy-tools':
            report = check_legacy_tools(root, args.fix)
        else:
            report = check_version(root, args.release_tag, since_tag, args.require_annotated_tag)
        status |= report.emit()
    return status


if __name__ == '__main__':
    sys.exit(main())
