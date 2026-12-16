#!/usr/bin/env python3
"""Tests de scripts/ci/check_release_fails_closed.py (BEP-4785)."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name('check_release_fails_closed.py')
ROOT = Path(__file__).resolve().parents[2]

LEGACY = '''name: Release Plugin
jobs:
  upload_dev:
    steps:
      - name: Upload candidate to Beply dev
        run: |
          if [ -z "$BEPLY_CI_TOKEN" ]; then
            echo "::warning::BEPLY_DEV_CI_TOKEN or BEPLY_CI_TOKEN not configured. Skipping dev platform upload."
            exit 0
          fi
          if [ "$HTTP_CODE" = "409" ]; then
            exit 0
          fi
'''

WITNESS_BAD = '''name: Reusable Immutable Plugin Candidate
jobs:
  publish:
    steps:
      - run: |
          HTTP_CODE="$(curl -sS -G -o x -w '%{http_code}' \\
            --data-urlencode "version=${PREVIOUS_VERSION}" \\
            --data-urlencode "releaseTrack=${RELEASE_TRACK}" \\
            "${BEPLY_API_URL}/api/v1/plugins/release-witness")"
'''


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), '--root', str(root), *args], capture_output=True, text=True)


class ReleaseFailsClosedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / '.github/workflows').mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_missing_secret_skip_fails_and_fix_makes_it_fail_closed(self) -> None:
        path = self.root / '.github/workflows/release.yml'
        path.write_text(LEGACY)
        result = run(self.root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('exit 0 si falta un secreto', result.stdout)
        self.assertIn('release propia', result.stdout)
        self.assertEqual(run(self.root, '--fix').returncode, 0)
        fixed = path.read_text()
        self.assertIn('::error::BEPLY_DEV_CI_TOKEN or BEPLY_CI_TOKEN not configured. Refusing to skip', fixed)
        self.assertEqual(fixed.count('exit 1'), 1)
        self.assertEqual(fixed.count('exit 0'), 1, 'el 409 ya aprobado sigue siendo un éxito legítimo')
        self.assertEqual(run(self.root).returncode, 0)

    def test_witness_with_release_track_and_no_source_fails(self) -> None:
        (self.root / '.github/workflows/reusable-immutable-plugin-candidate.yml').write_text(WITNESS_BAD)
        result = run(self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn('responde 400', result.stdout)

    @unittest.skipUnless('name = BeplyPluginTemplate' in (ROOT / 'facturascripts.ini').read_text(), 'solo en la plantilla')
    def test_template_workflows_are_clean(self) -> None:
        result = run(ROOT)
        self.assertEqual(result.returncode, 0, result.stdout)


if __name__ == '__main__':
    unittest.main()
