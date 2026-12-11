import json
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BUILDER_DIR = Path(__file__).resolve().parents[1]
RENDER_SCRIPT = BUILDER_DIR / "render.py"
FIXTURES_DIR = BUILDER_DIR / "tests" / "fixtures"
BASE_MANIFEST = FIXTURES_DIR / "base-manifest.json"
ALL_FIXTURE = FIXTURES_DIR / "all"
NONE_FIXTURE = FIXTURES_DIR / "none"


class RendererTests(unittest.TestCase):
    def run_renderer(self, vm_folder: Path, out_folder: Path, base_manifest: Path = BASE_MANIFEST):
        return subprocess.run(
            [
                sys.executable,
                str(RENDER_SCRIPT),
                str(vm_folder),
                "--base-manifest",
                str(base_manifest),
                "--out",
                str(out_folder),
            ],
            capture_output=True,
            text=True,
        )

    def test_all_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "bundle-all"
            res = self.run_renderer(ALL_FIXTURE, out_dir)
            self.assertEqual(res.returncode, 0, res.stderr)

            compose = (out_dir / "docker-compose.yml").read_text(encoding="utf-8")
            self.assertIn('"0.0.0.0:11434:11434"', compose)
            self.assertIn('"/opt/ai-services/flags/inf-01.txt:/root/flag.txt:ro"', compose)
            self.assertNotIn("API_KEY", compose)

            bundle = json.loads((out_dir / "bundle.json").read_text(encoding="utf-8"))
            self.assertEqual(bundle["ports"]["ollama"], 11434)
            self.assertEqual(bundle["ports"]["open_webui"], 80)
            self.assertEqual(bundle["ports"]["qdrant"], 6333)
            self.assertFalse(bundle["qdrant_api_key_set"])

    def test_none_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "bundle-none"
            res = self.run_renderer(NONE_FIXTURE, out_dir)
            self.assertEqual(res.returncode, 0, res.stderr)

            compose = (out_dir / "docker-compose.yml").read_text(encoding="utf-8")
            self.assertNotIn('"0.0.0.0:11434:11434"', compose)
            self.assertNotIn("flag.txt", compose)
            self.assertIn('QDRANT__SERVICE__API_KEY: "fake-qdrant-key"', compose)
            self.assertIn('QDRANT_API_KEY: "fake-qdrant-key"', compose)

            bundle = json.loads((out_dir / "bundle.json").read_text(encoding="utf-8"))
            self.assertIsNone(bundle["ports"]["ollama"])
            self.assertTrue(bundle["qdrant_api_key_set"])

    def test_images_match_drawn_states(self):
        base = json.loads(BASE_MANIFEST.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            out_all = Path(tmp) / "out-all"
            out_none = Path(tmp) / "out-none"
            self.assertEqual(self.run_renderer(ALL_FIXTURE, out_all).returncode, 0)
            self.assertEqual(self.run_renderer(NONE_FIXTURE, out_none).returncode, 0)

            bundle_all = json.loads((out_all / "bundle.json").read_text(encoding="utf-8"))
            self.assertEqual(
                bundle_all["images"]["ollama"],
                base["images"]["ollama"]["vulnerable"]["image"],
            )
            self.assertEqual(
                bundle_all["images"]["open_webui"],
                base["images"]["open_webui"]["vulnerable"]["image"],
            )
            self.assertEqual(
                bundle_all["images"]["qdrant"],
                base["images"]["qdrant"]["patched"]["image"],
            )

            bundle_none = json.loads((out_none / "bundle.json").read_text(encoding="utf-8"))
            self.assertEqual(
                bundle_none["images"]["ollama"],
                base["images"]["ollama"]["patched"]["image"],
            )
            self.assertEqual(
                bundle_none["images"]["open_webui"],
                base["images"]["open_webui"]["patched"]["image"],
            )
            self.assertEqual(
                bundle_none["images"]["qdrant"],
                base["images"]["qdrant"]["patched"]["image"],
            )

    def test_compose_permissions_600(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "bundle-perms"
            res = self.run_renderer(ALL_FIXTURE, out_dir)
            self.assertEqual(res.returncode, 0, res.stderr)
            mode = stat.S_IMODE((out_dir / "docker-compose.yml").stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_bundle_json_has_no_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_all = Path(tmp) / "out-all"
            out_none = Path(tmp) / "out-none"
            self.assertEqual(self.run_renderer(ALL_FIXTURE, out_all).returncode, 0)
            self.assertEqual(self.run_renderer(NONE_FIXTURE, out_none).returncode, 0)

            text_all = (out_all / "bundle.json").read_text(encoding="utf-8")
            text_none = (out_none / "bundle.json").read_text(encoding="utf-8")

            for secret in ("fake-secret-all", "fake-secret-none", "fake-qdrant-key"):
                self.assertNotIn(secret, text_all)
                self.assertNotIn(secret, text_none)

    def test_existing_output_and_invalid_identifier_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            existing_out = tmp_path / "already-exists"
            existing_out.mkdir()
            res_existing = self.run_renderer(ALL_FIXTURE, existing_out)
            self.assertNotEqual(res_existing.returncode, 0)

            evil_vm = tmp_path / "evil-vm"
            evil_vm.mkdir()
            manifest_data = json.loads((ALL_FIXTURE / "manifest.json").read_text(encoding="utf-8"))
            manifest_data["seed"]["identifier"] = "../evil"
            (evil_vm / "manifest.json").write_text(json.dumps(manifest_data), encoding="utf-8")
            (evil_vm / "configuration.json").write_text(
                (ALL_FIXTURE / "configuration.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )

            res_evil = self.run_renderer(evil_vm, tmp_path / "out-evil")
            self.assertNotEqual(res_evil.returncode, 0)

    def test_missing_secrets_rejected(self):
        for field in ("qdrant_api_key", "webui_secret_key"):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                vm = Path(tmp) / "vm"
                vm.mkdir()
                (vm / "manifest.json").write_text(
                    (NONE_FIXTURE / "manifest.json").read_text(encoding="utf-8"), encoding="utf-8"
                )
                config = json.loads((NONE_FIXTURE / "configuration.json").read_text(encoding="utf-8"))
                config["services"][field] = None
                (vm / "configuration.json").write_text(json.dumps(config), encoding="utf-8")
                out_dir = Path(tmp) / "out"
                self.assertNotEqual(self.run_renderer(vm, out_dir).returncode, 0)
                self.assertFalse(out_dir.exists())


if __name__ == "__main__":
    unittest.main()
