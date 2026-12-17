#!/usr/bin/env python3
"""Tests de los scripts del CI común (Ola 0): política de cores, i18n, calidad de tests, suelo de
cobertura, convivencia, gate E2E y apply_common_ci.py. Ejecuta: python3 -B -m unittest scripts/ci/test_common_ci.py
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "template"))

import check_i18n  # noqa: E402
import check_tests_quality  # noqa: E402
import coexistence_scan  # noqa: E402
import common_ci_prepare  # noqa: E402
import coverage_floor  # noqa: E402
import e2e_result_gate  # noqa: E402
import facturascripts_matrix_policy as policy  # noqa: E402

LANGS = ("es_ES", "ca_ES", "va_ES", "gl_ES", "eu_ES", "en_EN")
SHA = "a" * 40


def write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(content), encoding="utf-8")
    return path


def quiet(fn, *args, **kwargs):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = fn(*args, **kwargs)
    return code, buf.getvalue()


def matrix(supported, canary=(), default="v2025.71"):
    return json.dumps({"schema": 1, "defaultRef": default, "supported": list(supported), "canary": list(canary)})


GOOD = [{"ref": "v2025.71", "required": True, "php": "8.2"}, {"ref": "v2026.72", "required": True, "php": "8.2"},
        {"ref": "v2026.8", "required": True, "php": "8.4"}]


class MatrixPolicyTest(unittest.TestCase):
    def test_good_matrix_passes_and_emits_three_required_cores(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, ".beply/facturascripts-matrix.json", matrix(GOOD))
            self.assertEqual(policy.check_matrix(policy.load_matrix(root)), [])
            emitted = json.loads(policy.emit(policy.load_matrix(root)).split("=", 1)[1])
            self.assertEqual([m["ref"] for m in emitted], ["v2025.71", "v2026.72", "v2026.8"])
            self.assertEqual(emitted[2]["php"], "8.4")

    def test_canary_2026_8_fails_and_fix_promotes_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, ".beply/facturascripts-matrix.json",
                  matrix(GOOD[:2], canary=[{"ref": "v2026.8", "php": "8.4", "required": False}]))
            write(root, ".github/workflows/tests.yml", """\
                jobs:
                  unit:
                    continue-on-error: ${{ matrix.canary || false }}
                    strategy:
                      matrix:
                        include:
                          - facturascripts-ref: 'v2025.71'
                            php-version: '8.2'
                          - facturascripts-ref: 'v2026.72'
                            php-version: '8.2'
                          - facturascripts-ref: 'v2026.8'
                            php-version: '8.4'
                            canary: true
                """)
            errors = policy.check_matrix(policy.load_matrix(root)) + policy.check_workflows(root)
            self.assertTrue(any("canary" in e for e in errors))
            self.assertTrue(any("tests.yml:13" in e for e in errors))
            self.assertTrue(policy.fix_matrix(root))
            self.assertEqual(policy.fix_workflows(root), [".github/workflows/tests.yml"])
            self.assertEqual(policy.check_matrix(policy.load_matrix(root)) + policy.check_workflows(root), [])
            self.assertIn("canary: false", (root / ".github/workflows/tests.yml").read_text())

    def test_hardcoded_matrix_missing_a_core_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, ".beply/facturascripts-matrix.json", matrix(GOOD))
            write(root, ".github/workflows/tests.yml", """\
                jobs:
                  unit:
                    strategy:
                      matrix:
                        include:
                          - facturascripts-ref: 'v2025.71'
                          - facturascripts-ref: 'v2026.72'
                """)
            self.assertTrue(any("sin v2026.8" in e for e in policy.check_workflows(root)))

    def test_prepare_rejects_caller_pinned_to_other_sha(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, ".beply/facturascripts-matrix.json", matrix(GOOD))
            write(root, ".github/workflows/beply-common-ci.yml",
                  f"jobs:\n  q:\n    uses: beply-es/BeplyPluginTemplate/.github/workflows/reusable-plugin-quality.yml@{'b' * 40}\n")
            code, out = quiet(common_ci_prepare.main, ["--root", tmp, "--plugin-folder", "Demo", "--template-ref", SHA])
            self.assertEqual(code, 1)
            self.assertIn("no coincide", out)


class I18nTest(unittest.TestCase):
    def plugin(self, tmp: str, catalog=None, extra_langs=()):
        root = Path(tmp) / "Demo"
        catalog = catalog or {"demo-title": "Demostración", "demo-save": "Guardar demo"}
        for lang in LANGS + tuple(extra_langs):
            data = dict(catalog)
            if lang != "es_ES":
                data = {k: f"{v} [{lang}]" for k, v in catalog.items()}
            write(root, f"Translation/{lang}.json", json.dumps(data))
        core = Path(tmp) / "core"
        write(core, "es_ES.json", json.dumps({"save": "Guardar", "sales": "Ventas"}))
        return root, core

    def run_checker(self, root, core):
        return check_i18n.Checker(root, [core], []).run()

    def test_unknown_key_and_literals_are_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, core = self.plugin(tmp)
            write(root, "Controller/ListDemo.php", """\
                <?php
                class ListDemo {
                    public function getPageData(): array {
                        $data['menu'] = 'sales';
                        $data['title'] = 'Listado de demos';
                        return $data;
                    }
                    protected function createViews() {
                        $this->addView('ListDemo', 'Demo', 'demo-title', 'fas fa-box');
                        Tools::log()->warning('demo-missing-key');
                        Tools::log()->warning('prefijo-' . $code);
                        $this->addFilterSelect('ListDemo', 'Estado del demo', 'status', []);
                    }
                }
                """)
            write(root, "XMLView/ListDemo.xml", '<view><columns><column name="code" title="Código interno"/>'
                                               '<column name="x" title="save"/></columns></view>')
            write(root, "View/Demo.html.twig", "<h1>{{ trans('demo-title') }}</h1>\n<p>Texto sin traducir</p>\n"
                                               "{{ trans('demo-' ~ kind) }}\n<input placeholder=\"Buscar cliente\">")
            write(root, "Assets/JS/demo.js", "setToast('Guardado correctamente', 'success');\nconsole.log('debug value');")
            rules = [(f.rule, f.message) for f in self.run_checker(root, core)]
            msgs = "\n".join(m for _, m in rules)
            self.assertIn("«demo-missing-key»", msgs)
            self.assertIn("getPageData: «Listado de demos»", msgs)
            self.assertIn("addFilter*: «Estado del demo»", msgs)
            self.assertIn("«Código interno»", msgs)
            self.assertIn("«Texto sin traducir»", msgs)
            self.assertIn("placeholder=: «Buscar cliente»", msgs)
            self.assertIn("«Guardado correctamente»", msgs)
            self.assertNotIn("prefijo-", msgs)
            self.assertNotIn("demo-'", msgs)
            self.assertNotIn("debug value", msgs)
            self.assertNotIn("«save»", msgs)

    def test_missing_required_language_and_partial_extra_language(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, core = self.plugin(tmp, extra_langs=("de_DE",))
            (root / "Translation/eu_ES.json").unlink()
            data = json.loads((root / "Translation/de_DE.json").read_text())
            data.pop("demo-save")
            (root / "Translation/de_DE.json").write_text(json.dumps(data))
            rules = {f.rule for f in self.run_checker(root, core) if f.level == "error"}
            self.assertEqual(rules, {"I18N10", "I18N13"})

    def test_identical_to_spanish_is_a_warning_with_allowlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, core = self.plugin(tmp)
            data = json.loads((root / "Translation/gl_ES.json").read_text())
            data["demo-save"] = "Guardar demo"
            (root / "Translation/gl_ES.json").write_text(json.dumps(data))
            found = [f for f in self.run_checker(root, core) if f.rule == "I18N14"]
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0].level, "warn")
            write(root, ".beply/i18n-allowlist.json", json.dumps({"gl_ES": ["demo-save"]}))
            self.assertEqual([f for f in self.run_checker(root, core) if f.rule == "I18N14"], [])

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, core = self.plugin(tmp)
            code, _ = quiet(check_i18n.main, ["--root", str(root), "--core-translations", str(core)])
            self.assertEqual(code, 0)
            write(root, "XMLView/EditDemo.xml", '<view><group name="g" title="Datos generales"/></view>')
            code, out = quiet(check_i18n.main, ["--root", str(root), "--core-translations", str(core)])
            self.assertEqual(code, 1)
            self.assertIn("I18N12", out)


class TestsQualityTest(unittest.TestCase):
    def test_source_reading_php_test_is_flagged_unless_static_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "Test/DemoTest.php", """\
                <?php
                class DemoTest extends TestCase {
                    public function testControllerHasGuard(): void {
                        $code = file_get_contents(dirname(__DIR__) . '/Controller/ListDemo.php');
                        $this->assertStringContainsString('checkPermission', $code);
                    }

                    public function testTranslationsParity(): void {
                        $json = file_get_contents(dirname(__DIR__) . '/Translation/es_ES.json');
                        $this->assertNotEmpty($json);
                    }

                    public function testUsesHelper(): void {
                        $this->assertStringContainsString('x', $this->source());
                    }

                    /**
                     * @group static-contract
                     */
                    public function testDeclaredStatic(): void {
                        $this->assertNotEmpty(file_get_contents(dirname(__DIR__) . '/Lib/Service.php'));
                    }

                    private function source(): string {
                        return (string)file_get_contents(dirname(__DIR__) . '/Model/Demo.php');
                    }
                }
                """)
            checker = check_tests_quality.Checker(root)
            found = [f for f in checker.run() if f.rule == "TST10"]
            names = sorted(f.message.split("(")[0] for f in found)
            self.assertEqual(names, ["testControllerHasGuard", "testUsesHelper"])
            self.assertIn("Test/DemoTest.php::testDeclaredStatic", checker.static_tests)

    def test_matrix_cannot_cite_static_contract_and_critical_flows_need_restricted_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "tests/e2e/static.spec.ts", "// beply-static-contract: lee el twig\n"
                                                    "const src = readFileSync('../../View/Demo.html.twig', 'utf8')\n")
            write(root, "Test/main/PayRuntimeTest.php", "<?php\n/** @group restricted-user */\nclass PayRuntimeTest {}\n")
            write(root, "docs/testing/ui-coverage-matrix.json", json.dumps({"schema": 2, "surfaces": [{"controls": [
                {"id": "a", "testIds": ["tests/e2e/static.spec.ts::x"]},
                {"id": "pay", "critical": "money", "testIds": [], "runtimeTestIds": []},
                {"id": "perm", "critical": "permissions", "runtimeTestIds": ["Test/main/PayRuntimeTest.php::testDenied"]},
            ]}]}))
            rules = [(f.rule, f.message[:4]) for f in check_tests_quality.Checker(root).run()]
            self.assertIn(("TST11", "a: l"), rules)
            self.assertIn(("TST14", "pay "), rules)
            self.assertFalse(any(r == "TST14" and m.startswith("perm") for r, m in rules))

    def test_e2e_seeding_requires_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "tests/e2e/flow.spec.ts", """\
                import { execSync } from 'node:child_process'
                test('x', async ({ page, request }) => {
                  execSync('php Tests/seed-settings.php')
                  // beply-seed: cliente previo, el flujo probado es la factura
                  execSync('php Tests/seed-customer.php')
                  await request.post('/api/3/clientes', { data: {} })
                })
                """)
            found = [f.line for f in check_tests_quality.Checker(root).run() if f.rule == "TST12"]
            self.assertEqual(found, [3, 6])


class CoverageFloorTest(unittest.TestCase):
    def clover(self, tmp: Path, covered: int, total: int) -> Path:
        lines = "".join(f'<line num="{i}" type="stmt" count="{1 if i <= covered else 0}"/>' for i in range(1, total + 1))
        return write(tmp, "clover.xml", f'<coverage><project><file name="/w/facturascripts/Plugins/Demo/Lib/Svc.php">'
                                        f'{lines}</file></project></coverage>')

    def test_floor_missing_below_and_ratchet(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "Demo"
            write(root, "Lib/Svc.php", "<?php class Svc { public function a() { return 1; } }")
            clover = self.clover(base, 6, 10)
            code, out = quiet(coverage_floor.main, ["--root", str(root), "--clover", str(clover)])
            self.assertEqual(code, 1)
            self.assertIn("COV10", out)
            write(root, ".beply/coverage-floor.json", json.dumps({"schema": 1, "lines": 70}))
            code, out = quiet(coverage_floor.main, ["--root", str(root), "--clover", str(clover)])
            self.assertEqual(code, 1)
            self.assertIn("COV11", out)
            write(root, ".beply/coverage-floor.json", json.dumps({"schema": 1, "lines": 55}))
            base_floor = write(base, "base.json", json.dumps({"schema": 1, "lines": 58}))
            code, out = quiet(coverage_floor.main, ["--root", str(root), "--clover", str(clover), "--base-floor", str(base_floor)])
            self.assertEqual(code, 1)
            self.assertIn("COV12", out)
            code, out = quiet(coverage_floor.main, ["--root", str(root), "--clover", str(clover), "--update"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads((root / ".beply/coverage-floor.json").read_text())["lines"], 60.0)

    def test_product_file_absent_from_clover_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "Demo"
            write(root, "Lib/Svc.php", "<?php class Svc { public function a() { return 1; } }")
            write(root, "Model/Other.php", "<?php class Other { public function b() { return 2; } }")
            write(root, ".beply/coverage-floor.json", json.dumps({"schema": 1, "lines": 0}))
            code, out = quiet(coverage_floor.main, ["--root", str(root), "--clover", str(self.clover(base, 10, 10))])
            self.assertEqual(code, 1)
            self.assertIn("COV13 Model/Other.php", out)


    def test_runner_path_with_repo_named_like_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "Demo"
            write(root, "Lib/Svc.php", "<?php class Svc { public function a() { return 1; } }")
            write(root, ".beply/coverage-floor.json", json.dumps({"schema": 1, "lines": 50}))
            lines = "".join(f'<line num="{i}" type="stmt" count="1"/>' for i in range(1, 5))
            clover = write(base, "clover.xml", '<coverage><project><file name="/home/runner/_work/Demo/Demo/'
                                               f'facturascripts/Plugins/Demo/Lib/Svc.php">{lines}</file></project></coverage>')
            code, out = quiet(coverage_floor.main, ["--root", str(root), "--clover", str(clover)])
            self.assertEqual(code, 0, out)
            self.assertNotIn("COV13", out)


class CoexistenceTest(unittest.TestCase):
    def test_same_controller_fails_unless_accepted_with_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "BeplyTesoreria", Path(tmp) / "PlazosPago"
            for root in (a, b):
                write(root, "Controller/ListFormaPago.php", "<?php class ListFormaPago {}")
                write(root, "Lib/ServicioAnticipos.php", "<?php class ServicioAnticipos {}")
            code, out = quiet(coexistence_scan.main, ["--a", str(a), "--b", str(b)])
            self.assertEqual(code, 1)
            self.assertIn("COEX10", out)
            self.assertIn("COEX15", out)
            write(a, ".beply/coexistence.json", json.dumps({"schema": 1, "partners": [{
                "folder": "PlazosPago", "accepted": [{"rule": "COEX10", "path": "Controller/ListFormaPago.php",
                                                      "resolution": "PlazosPago extiende; Tesorería no lo sustituye"}]}]}))
            code, _ = quiet(coexistence_scan.main, ["--a", str(a), "--b", str(b)])
            self.assertEqual(code, 0)


class E2EGateTest(unittest.TestCase):
    def report(self, statuses, files=("smoke.spec.ts",)):
        specs = [{"title": f"t{i}", "file": files[i % len(files)], "tests": [{"status": s, "results": [{"status": s}]}]}
                 for i, s in enumerate(statuses)]
        return {"config": {"rootDir": ""}, "suites": [{"file": f, "specs": [s for s in specs if s["file"] == f]} for f in files],
                "stats": {}}

    def test_inventory_requires_every_spec_in_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "tests/e2e/smoke.spec.ts", "test()")
            write(root, "tests/e2e/flow.spec.ts", "test()")
            rep = self.report(["expected"])
            rep["config"]["rootDir"] = str(root / "tests" / "e2e")
            listing = write(root, "list.json", json.dumps(rep))
            code, out = quiet(e2e_result_gate.main, ["inventory", "--root", tmp, "--list", str(listing)])
            self.assertEqual(code, 1)
            self.assertIn("tests/e2e/flow.spec.ts", out)
            write(root, ".beply/e2e-excluded.json", json.dumps({"schema": 1, "excluded": [
                {"spec": "tests/e2e/flow.spec.ts", "reason": "necesita OCR real; corre en devtono-e2e", "owner": "tono"}]}))
            code, _ = quiet(e2e_result_gate.main, ["inventory", "--root", tmp, "--list", str(listing)])
            self.assertEqual(code, 0)

    def test_result_rejects_failed_skipped_and_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for statuses, expected_code, token in ((["expected", "expected"], 0, ""), (["expected", "unexpected"], 1, "E2E12"),
                                                   (["expected", "skipped"], 1, "E2E13"), ([], 1, "E2E11")):
                rep = self.report(statuses)
                rep["config"]["rootDir"] = str(root / "tests" / "e2e")
                path = write(root, "rep.json", json.dumps(rep))
                code, out = quiet(e2e_result_gate.main, ["result", "--root", tmp, "--report", str(path)])
                self.assertEqual(code, expected_code, out)
                self.assertIn(token, out)


class ApplyCommonCiTest(unittest.TestCase):
    def test_apply_on_a_plugin_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Demo"
            write(root, "facturascripts.ini", "name = Demo\nversion = 1.0\n")
            write(root, ".beply/facturascripts-matrix.json",
                  matrix(GOOD[:2], canary=[{"ref": "v2026.8", "php": "8.4", "required": False}]))
            write(root, "Test/SrcTest.php", """\
                <?php
                class SrcTest {
                    public function testReadsSource(): void {
                        $this->assertNotEmpty(file_get_contents(__DIR__ . '/../Lib/A.php'));
                    }

                    /** Una línea de doc. */
                    public function testOneLineDoc(): void {
                        $this->assertNotEmpty(file_get_contents(__DIR__ . '/../Model/B.php'));
                    }

                    /**
                     * Doc multilínea.
                     */
                    public function testMultiLineDoc(): void {
                        $this->assertNotEmpty(file_get_contents(__DIR__ . '/../View/C.html.twig'));
                    }
                }
                """)
            for lang in LANGS:
                write(root, f"Translation/{lang}.json", json.dumps({"demo": "x" if lang == "es_ES" else lang}))
            script = HERE.parent / "template" / "apply_common_ci.py"
            out = subprocess.run([sys.executable, "-B", str(script), "--plugin", str(root), "--template-ref", SHA,
                                  "--mark-static-contracts"], capture_output=True, text=True, check=True).stdout
            self.assertIn("3 tests marcados", out)
            caller = (root / ".github/workflows/beply-common-ci.yml").read_text()
            self.assertIn(f"reusable-plugin-quality.yml@{SHA}", caller)
            self.assertIn(f"template_ref: {SHA}", caller)
            self.assertNotIn("coexistence", caller.split("jobs:", 1)[1])
            self.assertEqual(policy.check_matrix(policy.load_matrix(root)), [])
            self.assertTrue((root / ".beply/coverage-floor.json").is_file())
            test_src = (root / "Test/SrcTest.php").read_text()
            self.assertEqual(test_src.count("@group static-contract"), 3)
            self.assertIn("/**\n     * Una línea de doc.\n     *\n     * @group static-contract\n     */", test_src)
            if subprocess.run(["php", "-v"], capture_output=True).returncode == 0:
                lint = subprocess.run(["php", "-l", str(root / "Test/SrcTest.php")], capture_output=True, text=True)
                self.assertEqual(lint.returncode, 0, lint.stdout + lint.stderr)
            self.assertEqual([f for f in check_tests_quality.Checker(root).run() if f.rule == "TST10"], [])
            code, _ = quiet(common_ci_prepare.main, ["--root", str(root), "--plugin-folder", "Demo", "--template-ref", SHA])
            self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
