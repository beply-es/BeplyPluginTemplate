#!/usr/bin/env python3
"""End-to-end contract test: sync-template.mjs into a minimal consumer must pass quality_contract."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_SYNC_POLICY = ROOT / ".beply" / "template-sync.json"
PIN_SHA40 = "a" * 40


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def _init_git_repo(repo_dir: Path) -> None:
    _git(repo_dir, "init", "-q")
    _git(repo_dir, "config", "user.email", "ci@beply.es")
    _git(repo_dir, "config", "user.name", "Beply CI")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "initial")


def _build_pristine_template_snapshot(dest: Path) -> Path:
    """Create a pristine git checkout of the current template tree (including working edits)."""
    template_dir = dest / "BeplyPluginTemplate"
    shutil.copytree(
        ROOT,
        template_dir,
        ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "node_modules", "vendor"),
    )
    _init_git_repo(template_dir)
    return template_dir


def _build_minimal_consumer(dest: Path) -> Path:
    """Create a minimal consumer plugin repo containing only plugin-owned files."""
    consumer_dir = dest / "BeplyDemoConsumer"
    consumer_dir.mkdir(parents=True)

    release_yml = textwrap.dedent(f"""\
        name: Release Plugin
        on:
          push:
            tags: ['v*']
        permissions:
          actions: read
          contents: write
        jobs:
          verify_tests:
            name: Verify Tests Workflow
            uses: beply-es/BeplyPluginTemplate/.github/workflows/reusable-release-tag-gate.yml@{PIN_SHA40}
            with:
              expected_repo: beply-es/BeplyDemoConsumer
              expected_jobs: '["Quality Contract"]'
          docs_release_audit:
            name: Documentation Release Audit
            needs: verify_tests
            runs-on: ${{{{ vars.BEPLY_GHA_RUNNER == 'arc-runner-prio' && 'arc-runner-prio' || 'arc-runner-set' }}}}
            steps:
              - uses: actions/checkout@de0fac2e4500dabe0009e67214ff5f5447ce83dd
                with:
                  fetch-depth: 0
                  persist-credentials: false
              - name: Docs impact audit for immutable release tag
                env:
                  BEPLY_DOCS_AI_API_KEY: ${{{{ secrets.BEPLY_DOCS_AI_API_KEY }}}}
                  BEPLY_DOCS_AI_MODEL: ${{{{ secrets.BEPLY_DOCS_AI_MODEL }}}}
                  BEPLY_DOCS_AI_PROVIDER: ${{{{ secrets.BEPLY_DOCS_AI_PROVIDER || 'openai' }}}}
                  BEPLY_SKIP_DOCS_AI_AUDIT: ${{{{ vars.BEPLY_SKIP_DOCS_AI_AUDIT }}}}
                run: node scripts/ci/validate-docs-impact.mjs --require-ai
          publish_immutable_candidate:
            name: Publish Candidate
            needs: docs_release_audit
            uses: beply-es/BeplyPluginTemplate/.github/workflows/reusable-immutable-plugin-candidate.yml@{PIN_SHA40}
            with:
              contract_sha: {PIN_SHA40}
              release_track: main
    """)

    promote_prod_yml = textwrap.dedent(f"""\
        name: Promote Immutable Candidate To PROD
        on:
          workflow_dispatch:
        permissions:
          actions: read
          contents: read
        jobs:
          promote:
            name: Promote Candidate
            uses: beply-es/BeplyPluginTemplate/.github/workflows/reusable-promote-immutable-plugin-candidate.yml@{PIN_SHA40}
            with:
              contract_sha: {PIN_SHA40}
    """)

    impact_map = {
        "schema": 1,
        "plugin": "BeplyDemoConsumer",
        "versionFrom": "facturascripts.ini",
        "impacts": [
            {
                "id": "beplydemoconsumer-smoke",
                "basePage": {
                    "path": "programa-facturacion/modulos/demo",
                    "title": "Demo",
                },
                "pluginPage": {
                    "path": "docs/user/modulo.md",
                    "title": "BeplyDemoConsumer",
                },
                "surfaces": ["AdminPlugins"],
                "changes": {
                    "fields": [],
                    "actions": ["Demo"],
                    "flows": ["Demo"],
                    "permissions": [],
                },
                "tests": ["tests/e2e/smoke.spec.ts"],
                "status": "documented",
            }
        ],
    }

    files = {
        "facturascripts.ini": (
            "name = 'BeplyDemoConsumer'\n"
            "description = 'Minimal consumer plugin for template sync E2E test'\n"
            "version = 1.0\n"
            "min_version = 2025.71\n"
            "min_php = 8.2\n"
        ),
        "README.md": "# BeplyDemoConsumer\n",
        "Init.php": "<?php\nnamespace FacturaScripts\\Plugins\\BeplyDemoConsumer;\n",
        ".github/workflows/release.yml": release_yml,
        ".github/workflows/promote-prod.yml": promote_prod_yml,
        "Tools/manifest.json": json.dumps(
            {
                "schemaVersion": "beply.facturascripts-plugin-tools.v1",
                "plugin": {"name": "BeplyDemoConsumer"},
                "executionPolicy": {"humanReviewRequired": True},
                "tools": [],
            },
            indent=2,
        )
        + "\n",
        "docs/user/modulo.md": "# BeplyDemoConsumer\n",
        "docs/docs-sync/impact-map.json": json.dumps(impact_map, indent=2) + "\n",
        "docs/docs-sync/published-pages.json": json.dumps(
            {
                "schema": 1,
                "plugin": "BeplyDemoConsumer",
                "pages": [
                    {
                        "id": "beplydemoconsumer-smoke",
                        "localPath": "docs/user/modulo.md",
                        "publishedUrl": "https://beply.es/help/programa-facturacion/modulos/demo",
                        "baseUrl": "https://beply.es/help/programa-facturacion",
                    }
                ],
            },
            indent=2,
        )
        + "\n",
        "docs/testing/ui-coverage-matrix.json": json.dumps({"schema": 1, "routes": []}, indent=2) + "\n",
        "tests/e2e/smoke.spec.ts": "export {};\n",
        "phpunit.unit.xml.dist": "<phpunit/>\n",
        "phpunit.runtime.xml.dist": "<phpunit/>\n",
    }

    for rel_path, content in files.items():
        target = consumer_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    _init_git_repo(consumer_dir)
    return consumer_dir


class TemplateSyncConsumerE2ETest(unittest.TestCase):
    def test_all_template_sync_entries_exist_in_template_tree(self) -> None:
        policy = json.loads(TEMPLATE_SYNC_POLICY.read_text(encoding="utf-8"))
        missing = [
            rel
            for key in ("overwrite", "createIfMissing")
            for rel in policy.get(key, [])
            if not (ROOT / rel).exists()
        ]
        self.assertEqual([], missing, f"template-sync.json references missing files: {missing}")

    def test_sync_template_into_minimal_consumer_passes_quality_contract(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bep-2720-sync-e2e-") as tmp:
            tmp_path = Path(tmp)
            template_dir = _build_pristine_template_snapshot(tmp_path)
            consumer_dir = _build_minimal_consumer(tmp_path)

            sync = subprocess.run(
                [
                    "node",
                    str(template_dir / "scripts" / "template" / "sync-template.mjs"),
                    "--template-root",
                    str(template_dir),
                    "--apply",
                ],
                cwd=consumer_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                0,
                sync.returncode,
                f"sync-template.mjs failed:\nSTDOUT:\n{sync.stdout}\nSTDERR:\n{sync.stderr}",
            )

            # Workflow credential hygiene test must be present in every synced consumer.
            self.assertTrue(
                (consumer_dir / "scripts" / "ci" / "test_workflow_checkout_credentials.py").is_file(),
                "test_workflow_checkout_credentials.py must be synced into consumers",
            )
            # Template-only generator fixtures must not be forced into consumer repos.
            self.assertFalse(
                (consumer_dir / "scripts" / "template" / "test_fix_workflow_steps_outputs_in_run.py").exists(),
                "template-only generator test should remain scoped to BeplyPluginTemplate",
            )

            # Extract the exact quality_contract unittest step script from the synced tests.yml.
            synced_tests = yaml.safe_load(
                (consumer_dir / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
            )
            qc_steps = synced_tests["jobs"]["quality_contract"]["steps"]
            contract_step = next(
                step for step in qc_steps if step.get("name") == "Unit test immutable plugin artifact contract"
            )

            runner_temp = tmp_path / "runner-temp"
            runner_temp.mkdir(parents=True)
            env = {
                **os.environ,
                "PLUGIN_FOLDER": "BeplyDemoConsumer",
                "RUNNER_TEMP": str(runner_temp),
                "PATH": os.environ.get("PATH", "") + os.pathsep + str(Path(sys.executable).parent),
            }

            commands = [
                ("validate-template-contract", ["node", "scripts/ci/validate-template-contract.mjs"]),
                ("validate-release-model", ["node", "scripts/ci/validate-release-model.mjs"]),
                ("read-facturascripts-matrix", ["node", "scripts/ci/read-facturascripts-matrix.mjs"]),
                ("read-ci-dependencies", ["node", "scripts/ci/read-ci-dependencies.mjs"]),
                ("quality_contract_python_unittests", ["bash", "-euo", "pipefail", "-c", contract_step["run"]]),
                ("test_tests_workflow_triggers", [sys.executable, ".github/ci/test_tests_workflow_triggers.py"]),
                (
                    "node_contract_tests",
                    [
                        "node",
                        "--test",
                        "scripts/ci/test_source_provenance_manifest.mjs",
                        "scripts/ci/test_facturascripts_matrix.mjs",
                        "scripts/ci/test_ci_dependencies.mjs",
                        "scripts/ci/test_tools_contract.mjs",
                        "scripts/ci/test_docs_audit_credential.mjs",
                    ],
                ),
                ("validate-docs-impact", ["node", "scripts/ci/validate-docs-impact.mjs"]),
            ]

            for label, cmd in commands:
                with self.subTest(step=label):
                    res = subprocess.run(
                        cmd,
                        cwd=consumer_dir,
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(
                        0,
                        res.returncode,
                        f"quality_contract step '{label}' failed in synced minimal consumer:\n"
                        f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}",
                    )


if __name__ == "__main__":
    unittest.main(verbosity=2)
