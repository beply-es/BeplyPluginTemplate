#!/usr/bin/env python3
"""Tests de scripts/ci/plugin_hygiene.py (python3 -m unittest scripts/ci/test_plugin_hygiene.py)."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name('plugin_hygiene.py')
spec = importlib.util.spec_from_file_location('plugin_hygiene', SCRIPT)
hygiene = importlib.util.module_from_spec(spec)
assert spec.loader is not None
sys.modules['plugin_hygiene'] = hygiene
spec.loader.exec_module(hygiene)

TODAY = dt.date(2026, 12, 16)


def git(root: Path, *args: str) -> None:
    subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True)


class PluginFixture:
    def __init__(self, version: str = '2.3') -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        git(self.root, 'init', '-q', '-b', 'main')
        git(self.root, 'config', 'user.email', 'ci@example.invalid')
        git(self.root, 'config', 'user.name', 'CI')
        git(self.root, 'config', 'tag.gpgSign', 'false')
        git(self.root, 'config', 'commit.gpgSign', 'false')
        self.write('facturascripts.ini', f'name = Demo\nversion = {version}\nmin_version = 2025.71\n')
        self.write('CHANGELOG.md', f'# Changelog\n\n## v{version} - 2026-12-01\n\n- Algo.\n')

    def write(self, rel: str, text: str | bytes) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text, encoding='utf-8')
        return path

    def commit(self, message: str = 'c') -> None:
        git(self.root, 'add', '-A')
        git(self.root, 'commit', '-q', '-m', message, '--allow-empty')

    def close(self) -> None:
        self.tmp.cleanup()


DEUDA = """# Deuda de Demo

**Pendientes: 9** · Vencidas: 0 · Última revisión: 2026-01-01

| ID | Qué falta | Regla | Consecuencia | Responsable | Fecha y versión | Motivo | Plazo | Estado |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| D01 | Ayuda | Fase 4 | x | Tono | 2026-11-30 · 2.0 | m | 2.1 | Pendiente |
| D02 | Vídeo | Fase 4 | x | Saúl | 2026-11-30 · 2.0 | m | Siguiente versión | pendiente |
| D03 | IA real | 17b | x | coord-plugins | 2026-11-30 · 2.0 | m | 3.0 | pendiente |
| D04 | E2E | 17 | x | Tono | 2026-11-30 · 2.0 | m | Antes de la publicación oficial | pendiente |
| D05 | Algo | 17 | x | Tono | 2026-11-30 · 2.0 | m | 2.1 | Pagada en 2.2 |
| D06 | Fecha | 17 | x | Tono | 2026-11-30 · 2.0 | m | 2026-12-01 | pendiente |
"""


class DeudaTest(unittest.TestCase):
    def setUp(self) -> None:
        self.plugin = PluginFixture('2.3')
        self.plugin.write('DEUDA.md', DEUDA)

    def tearDown(self) -> None:
        self.plugin.close()

    def test_detects_false_header_agent_owner_and_vague_deadline(self) -> None:
        report = hygiene.check_deuda(self.plugin.root, fix=False, today=TODAY)
        messages = ' | '.join(m for _, m in report.errors)
        self.assertIn('cabecera desfasada', messages)
        self.assertIn('D03: responsable «coord-plugins» es un agente o un rol', messages)
        self.assertIn('D04: plazo «Antes de la publicación oficial»', messages)
        self.assertIn('Siguiente versión', messages)

    def test_fix_writes_computed_header_and_concrete_next_version(self) -> None:
        report = hygiene.check_deuda(self.plugin.root, fix=True, today=TODAY)
        text = (self.plugin.root / 'DEUDA.md').read_text(encoding='utf-8')
        self.assertIn(hygiene.HEADER_MARK, text)
        self.assertIn('**Pendientes: 5** · Vencidas: 3 (D01, vencía en 2.1; D02, vencía en 2.1; D06, vencía el 2026-12-01)'
                      ' · Sin plazo comprobable: 1 (D04) · Calculado para la versión 2.3', text)
        self.assertIn('| 2.1 (siguiente versión) |', text)
        self.assertTrue(report.fixed)
        again = hygiene.check_deuda(self.plugin.root, fix=False, today=TODAY)
        remaining = ' | '.join(m for _, m in again.errors)
        self.assertNotIn('cabecera desfasada', remaining)
        self.assertIn('coord-plugins', remaining)
        self.assertIn('D04', remaining)

    def test_fix_is_idempotent(self) -> None:
        hygiene.check_deuda(self.plugin.root, fix=True, today=TODAY)
        first = (self.plugin.root / 'DEUDA.md').read_text(encoding='utf-8')
        hygiene.check_deuda(self.plugin.root, fix=True, today=TODAY)
        self.assertEqual(first, (self.plugin.root / 'DEUDA.md').read_text(encoding='utf-8'))
        self.assertEqual(first.count(hygiene.HEADER_MARK), 1)

    def test_due_in_current_version_is_overdue_only_once_tagged(self) -> None:
        self.plugin.write('DEUDA.md', DEUDA.split('| D01')[0] + '| D01 | a | b | c | Tono | 2026-12-01 · 2.2 | m | 2.3 | pendiente |\n')
        hygiene.check_deuda(self.plugin.root, fix=True, today=TODAY)
        self.assertIn('Vencidas: 0', (self.plugin.root / 'DEUDA.md').read_text(encoding='utf-8'))
        self.plugin.commit()
        git(self.plugin.root, 'tag', 'v2.3')
        report = hygiene.check_deuda(self.plugin.root, fix=False, today=TODAY)
        self.assertTrue(any('Vencidas: 1 (D01, vencía en 2.3)' in m for _, m in report.errors))

    def test_no_deuda_file_is_ok(self) -> None:
        (self.plugin.root / 'DEUDA.md').unlink()
        self.assertEqual(hygiene.check_deuda(self.plugin.root, fix=False, today=TODAY).errors, [])


class FilesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.plugin = PluginFixture()
        hygiene.check_files(self.plugin.root, fix=True, client_denylist=[], require_denylist=False)

    def tearDown(self) -> None:
        self.plugin.close()

    def run_check(self, denylist=None, require=False):
        self.plugin.commit()
        return hygiene.check_files(self.plugin.root, fix=False, client_denylist=denylist, require_denylist=require)

    def test_clean_plugin_passes(self) -> None:
        self.plugin.write('Lib/Foo.php', '<?php\n')
        self.plugin.write('docs/legal-cleanroom/checklist_no_copia.md', 'ok')
        self.assertEqual(self.run_check(denylist=[]).errors, [])

    def test_forbidden_extensions_copies_and_size(self) -> None:
        self.plugin.write('docs/evidencias.zip', b'PK')
        self.plugin.write('Lib/Foo.php_', '<?php')
        self.plugin.write('Lib/Foo_copia.php', '<?php')
        self.plugin.write('docs/dump.sql', 'select 1;')
        self.plugin.write('Assets/big.bin', b'0' * (1024 * 1024 + 1))
        paths = {p for p, _ in self.run_check(denylist=[]).errors}
        self.assertTrue({'docs/evidencias.zip', 'Lib/Foo.php_', 'Lib/Foo_copia.php', 'docs/dump.sql', 'Assets/big.bin'} <= paths, paths)

    def test_docs_images_total_limit(self) -> None:
        for index in range(6):
            self.plugin.write(f'docs/evidencias/{index}.png', b'0' * (1000 * 1024))
        self.assertTrue(any(p == 'docs/' for p, _ in self.run_check(denylist=[]).errors))

    def test_allow_requires_reason(self) -> None:
        self.plugin.write('Tools/fixtures/seed.sql', 'select 1;')
        self.plugin.write('.beply/hygiene.json', json.dumps({'files': {'allow': [{'path': 'Tools/fixtures/*.sql'}]}}))
        errors = self.run_check(denylist=[]).errors
        self.assertTrue(any('sin motivo' in m or 'no tiene motivo' in m for _, m in errors))
        self.plugin.write('.beply/hygiene.json', json.dumps({'files': {'allow': [{'path': 'Tools/fixtures/*.sql', 'reason': 'semilla sintética de tests'}]}}))
        self.assertEqual(self.run_check(denylist=[]).errors, [])

    def test_client_names_without_leaking_them(self) -> None:
        self.plugin.write('docs/notas.md', 'Incidencia de Cliente Ficticio SL en producción')
        report = self.run_check(denylist=['cliente ficticio'])
        self.assertTrue(any(p == 'docs/notas.md' for p, _ in report.errors))
        self.assertFalse(any('ficticio' in m.lower() for _, m in report.errors))

    def test_missing_denylist_fails_when_required(self) -> None:
        self.assertTrue(self.run_check(denylist=None, require=True).errors)
        self.assertEqual(self.run_check(denylist=None, require=False).errors, [])

    def test_export_ignore_required(self) -> None:
        (self.plugin.root / '.gitattributes').unlink()
        self.assertTrue(any(p == '.gitattributes' for p, _ in self.run_check(denylist=[]).errors))


class DepsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.plugin = PluginFixture()
        self.plugin.write('.github/dependabot.yml', 'version: 2\nupdates: []\n')

    def tearDown(self) -> None:
        self.plugin.close()

    def check(self):
        self.plugin.commit()
        return hygiene.check_deps(self.plugin.root, fix=False)

    def test_ranges_and_unpinned_images_fail(self) -> None:
        self.plugin.write('composer.json', json.dumps({'require': {'php': '>=8.2', 'acme/lib': '^2.1', 'acme/ok': '1.2.3'}}))
        self.plugin.write('docker/Dockerfile', 'FROM python\nFROM node:latest\nFROM php:8.2-fpm-alpine\n')
        self.plugin.write('docker/requirements.txt', 'weasyprint\nrequests==2.32.3\n')
        messages = ' | '.join(m for _, m in self.check().errors)
        self.assertIn('acme/lib', messages)
        self.assertNotIn('acme/ok', messages)
        self.assertIn('imagen python sin versión', messages)
        self.assertIn('imagen node:latest', messages)
        self.assertIn('«weasyprint» sin versión exacta', messages)
        self.assertNotIn('php:8.2', messages)

    def test_vendored_library_must_be_declared_with_reason_for_dev(self) -> None:
        self.plugin.write('Assets/JS/vendor/ort/ort.min.js', '//')
        self.assertTrue(any('sin declarar' in m for _, m in self.check().errors))
        self.plugin.write('.beply/dependencies.json', json.dumps({'dependencies': [
            {'name': 'onnxruntime-web', 'version': '1.22.0-dev', 'ecosystem': 'vendored', 'path': 'Assets/JS/vendor/ort'}]}))
        self.assertTrue(any('desarrollo sin motivo' in m for _, m in self.check().errors))
        self.plugin.write('.beply/dependencies.json', json.dumps({'dependencies': [
            {'name': 'onnxruntime-web', 'version': '1.22.0', 'ecosystem': 'vendored', 'path': 'Assets/JS/vendor/ort', 'latestMajor': 2}]}))
        self.assertTrue(any('una mayor atrás' in m for _, m in self.check().errors))
        self.plugin.write('.beply/dependencies.json', json.dumps({'dependencies': [
            {'name': 'onnxruntime-web', 'version': '1.22.0', 'ecosystem': 'vendored', 'path': 'Assets/JS/vendor/ort', 'latestMajor': 2, 'reason': 'API 2 rompe el visor'}]}))
        self.assertEqual(self.check().errors, [])

    def test_dependabot_required(self) -> None:
        (self.plugin.root / '.github/dependabot.yml').unlink()
        self.assertTrue(self.check().errors)


class FinalTest(unittest.TestCase):
    def test_detects_and_fixes_final_classes(self) -> None:
        plugin = PluginFixture()
        try:
            plugin.write('Lib/A.php', '<?php\nfinal class A\n{\n    final public function x(): void {}\n}\n')
            plugin.write('Lib/Sub/B.php', '<?php\n  final readonly class B {}\n')
            plugin.write('Lib/C.php', '<?php\nclass C {}\n')
            self.assertEqual(len(hygiene.check_final(plugin.root, fix=False).errors), 2)
            hygiene.check_final(plugin.root, fix=True)
            self.assertEqual(hygiene.check_final(plugin.root, fix=False).errors, [])
            self.assertIn('final public function x', (plugin.root / 'Lib/A.php').read_text())
            self.assertIn('  readonly class B', (plugin.root / 'Lib/Sub/B.php').read_text())
        finally:
            plugin.close()


class LegacyToolsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.plugin = PluginFixture()
        self.plugin.write('Lib/BeplyToolProvider.php', '<?php\nclass BeplyToolProvider {}\n')
        self.plugin.write('Lib/BeplyAgentToolProvider.php', '<?php\nclass BeplyAgentToolProvider { function a() { return DemoToolsManifest::x() + DemoToolExecutor::y(); } }\n')
        self.plugin.write('Lib/DemoToolsManifest.php', '<?php\nclass DemoToolsManifest { function p() { return "/Tools/manifest.json"; } }\n')
        self.plugin.write('Lib/DemoToolExecutor.php', '<?php\nclass DemoToolExecutor {}\n')
        self.plugin.write('Tools/manifest.json', json.dumps({'tools': [], 'toolPacks': [], 'runtimeTools': []}))
        self.plugin.write('Test/DemoToolsManifestTest.php', '<?php // DemoToolsManifest\n')
        self.plugin.commit()

    def tearDown(self) -> None:
        self.plugin.close()

    def test_removes_whole_legacy_channel(self) -> None:
        self.assertEqual(len(hygiene.check_legacy_tools(self.plugin.root, fix=False).errors), 5)
        hygiene.check_legacy_tools(self.plugin.root, fix=True)
        for rel in ['Lib/BeplyAgentToolProvider.php', 'Lib/DemoToolsManifest.php', 'Lib/DemoToolExecutor.php', 'Tools/manifest.json', 'Test/DemoToolsManifestTest.php']:
            self.assertFalse((self.plugin.root / rel).exists(), rel)
        self.assertTrue((self.plugin.root / 'Lib/BeplyToolProvider.php').exists())
        self.plugin.commit()
        self.assertEqual(hygiene.check_legacy_tools(self.plugin.root, fix=False).errors, [])

    def test_dangling_references_after_deletion_fail(self) -> None:
        self.plugin.write('Test/ContractTest.php', "<?php // ['Lib/BeplyAgentToolProvider.php', 'Tools/manifest.json']\n")
        self.plugin.write('scripts/ci/custom.mjs', "requireFile('Tools/manifest.json')\n")
        self.plugin.commit()
        hygiene.check_legacy_tools(self.plugin.root, fix=True)
        self.plugin.commit()
        paths = {p for p, _ in hygiene.check_legacy_tools(self.plugin.root, fix=False).errors}
        self.assertEqual(paths, {'Test/ContractTest.php', 'scripts/ci/custom.mjs'})

    def test_live_reference_blocks_deletion(self) -> None:
        self.plugin.write('Lib/BeplyToolProvider.php', '<?php\nclass BeplyToolProvider { function a() { return DemoToolExecutor::y(); } }\n')
        self.plugin.commit()
        hygiene.check_legacy_tools(self.plugin.root, fix=True)
        self.assertTrue((self.plugin.root / 'Lib/BeplyAgentToolProvider.php').exists())

    def test_non_empty_manifest_is_kept(self) -> None:
        self.plugin.write('Tools/manifest.json', json.dumps({'tools': [{'name': 'x'}]}))
        self.plugin.commit()
        hygiene.check_legacy_tools(self.plugin.root, fix=True)
        self.assertTrue((self.plugin.root / 'Tools/manifest.json').exists())


class VersionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.plugin = PluginFixture('2.3')
        self.plugin.write('Lib/A.php', '<?php\n')
        self.plugin.commit()

    def tearDown(self) -> None:
        self.plugin.close()

    def errors(self, **kwargs) -> str:
        return ' | '.join(m for _, m in hygiene.check_version(self.plugin.root, kwargs.get('tag'), kwargs.get('since'), kwargs.get('annotated', False)).errors)

    def test_matching_ini_and_changelog_pass(self) -> None:
        self.assertEqual(self.errors(), '')

    def test_float_reading_of_ini_version(self) -> None:
        self.plugin.write('facturascripts.ini', 'name = Demo\nversion = 14.10\n')
        self.assertIn('se lee 14.1', self.errors())
        self.plugin.write('facturascripts.ini', 'name = Demo\nversion = 2.55\n')
        self.assertIn('dos decimales', self.errors())
        self.plugin.write('.beply/hygiene.json', json.dumps({'twoDecimalVersion': {'reason': 'ya publicada así; salta a 3.0'}}))
        self.assertNotIn('dos decimales', self.errors())

    def test_changelog_must_lead_with_ini_version(self) -> None:
        self.plugin.write('facturascripts.ini', 'name = Demo\nversion = 2.4\n')
        self.assertIn('la primera versión del CHANGELOG es 2.3', self.errors())

    def test_unreleased_between_versions_and_missing_tag_sections(self) -> None:
        self.plugin.write('CHANGELOG.md', '# C\n\n## v2.3\n\n- a\n\n## Unreleased\n\n- b\n\n## v2.1\n\n- c\n')
        self.plugin.commit()
        git(self.plugin.root, 'tag', 'v2.2')
        errors = self.errors()
        self.assertIn('Unreleased', errors)
        self.assertIn('el tag v2.2 no tiene sección', errors)
        self.assertNotIn('v2.2', self.errors(since='v2.3'))

    def test_code_changes_after_published_version_need_a_bump(self) -> None:
        git(self.plugin.root, 'tag', 'v2.3')
        self.plugin.write('docs/x.md', 'solo docs')
        self.plugin.commit()
        self.assertEqual(self.errors(), '')
        self.plugin.write('Lib/A.php', '<?php // arreglo\n')
        self.plugin.commit()
        self.assertIn('v2.3 ya está publicado', self.errors())

    def test_release_tag_must_match_and_grow(self) -> None:
        git(self.plugin.root, 'tag', 'v2.3')
        self.assertEqual(self.errors(tag='v2.3'), '')
        self.assertIn('no coincide', self.errors(tag='v2.4'))
        git(self.plugin.root, 'tag', 'v2.5', 'HEAD')
        self.assertIn('no es mayor que la última publicada 2.5', self.errors(tag='v2.3'))

    def test_annotated_tag_and_declared_debt(self) -> None:
        self.plugin.write('DEUDA.md', DEUDA)
        self.plugin.commit()
        git(self.plugin.root, 'tag', 'v2.3')
        self.assertIn('tag anotado', self.errors(tag='v2.3', annotated=True))
        git(self.plugin.root, 'tag', '-d', 'v2.3')
        git(self.plugin.root, 'tag', '-a', 'v2.3', '-m', 'v2.3\n\nDeuda: D01 D02 D03')
        errors = self.errors(tag='v2.3', annotated=True)
        self.assertNotIn('tag anotado', errors)
        self.assertIn('D04', errors)
        self.assertNotIn('D01', errors)


class CliTest(unittest.TestCase):
    def test_all_rejects_fix(self) -> None:
        plugin = PluginFixture()
        try:
            result = subprocess.run(['python3', str(SCRIPT), 'all', '--fix', '--root', str(plugin.root)], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
        finally:
            plugin.close()


if __name__ == '__main__':
    unittest.main()
