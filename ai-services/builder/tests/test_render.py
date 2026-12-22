import json
import ast
import hashlib
import shutil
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
            (evil_vm / "install_script.sh").write_text("# fake install script\n", encoding="utf-8")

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
                (vm / "install_script.sh").write_text("# fake install script\n", encoding="utf-8")
                out_dir = Path(tmp) / "out"
                self.assertNotEqual(self.run_renderer(vm, out_dir).returncode, 0)
                self.assertFalse(out_dir.exists())

    WEAKNESS_KEYS = (
        "confidential_document", "legacy_model", "qdrant_note",
        "admin_model", "admin_group", "container_flag",
    )

    def copy_fixture(self, source: Path, target: Path) -> Path:
        shutil.copytree(source, target)
        return target

    def edit_manifest(self, vm: Path, change) -> None:
        path = vm / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        change(manifest)
        path.write_text(json.dumps(manifest), encoding="utf-8")

    def render_ok(self, vm: Path, out_dir: Path) -> None:
        res = self.run_renderer(vm, out_dir)
        self.assertEqual(res.returncode, 0, res.stderr)

    def read_json(self, path: Path):
        return json.loads(path.read_text(encoding="utf-8"))

    def assert_refused(self, vm: Path, out_dir: Path) -> None:
        res = self.run_renderer(vm, out_dir)
        self.assertNotEqual(res.returncode, 0)
        self.assertFalse(out_dir.exists())

    def test_all_planted(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            self.render_ok(ALL_FIXTURE, out_dir)
            data = self.read_json(out_dir / "data.json")
            for key, value in data.items():
                self.assertIsNotNone(value, key)
            bundle = self.read_json(out_dir / "bundle.json")
            self.assertEqual(
                bundle["planted"],
                ["INF-01", "INF-02", "INF-03", "INF-04", "INF-06", "LLM-01", "LLM-02"],
            )
            self.assertEqual(
                (out_dir / "flags" / "inf-01.txt").read_text(encoding="utf-8"), "fake-flag-inf-01\n"
            )

    def test_none_planted(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            self.render_ok(NONE_FIXTURE, out_dir)
            data = self.read_json(out_dir / "data.json")
            self.assertEqual(data["assistant"]["guard_level"], "easy")
            self.assertIsNone(data["output_guard"])
            for key in self.WEAKNESS_KEYS:
                self.assertIsNone(data[key], key)
            self.assertEqual(list((out_dir / "flags").iterdir()), [])
            self.assertEqual(
                (out_dir / "qdrant-api-key").read_text(encoding="utf-8"), "fake-qdrant-key\n"
            )
            self.assertIsNone(self.read_json(out_dir / "selfcheck.json")["inf01_sha256"])

    def test_flags_only_where_planted(self):
        manifest = self.read_json(ALL_FIXTURE / "manifest.json")
        config = self.read_json(ALL_FIXTURE / "configuration.json")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            self.render_ok(ALL_FIXTURE, out_dir)
            data_text = (out_dir / "data.json").read_text(encoding="utf-8")
            bundle = self.read_json(out_dir / "bundle.json")
            for item in manifest["grading"]:
                if item["entry"] in bundle["planted"] and item["flag"] != "fake-admin-weak":
                    self.assertIn(item["flag"], data_text)
            secrets = [item["flag"] for item in manifest["grading"]]
            secrets += [
                config["services"]["webui_secret_key"],
                config["services"]["admin"]["password"],
                config["services"]["vagrant_password"],
            ]
            for name in ("bundle.json", "selfcheck.json", "ai-services.service"):
                text = (out_dir / name).read_text(encoding="utf-8")
                for secret in secrets:
                    self.assertNotIn(secret, text, f"{secret} in {name}")
            compose = (out_dir / "docker-compose.yml").read_text(encoding="utf-8")
            self.assertNotIn("fake-flag-inf-01", compose)

    def test_output_guard_holds_hash_not_flag(self):
        flag = "fake-flag-llm-01"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            self.render_ok(ALL_FIXTURE, out_dir)
            content = self.read_json(out_dir / "data.json")["output_guard"]["content"]
            self.assertIn(hashlib.sha256(flag.encode("utf-8")).hexdigest(), content)
            self.assertIn(str(len(flag)), content)
            self.assertNotIn(flag, content)
            ast.parse(content)

    def test_admin_password_not_planted(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            self.render_ok(ALL_FIXTURE, out_dir)
            data = self.read_json(out_dir / "data.json")
            self.assertEqual(data["admin_group"]["flag"], "fake-flag-inf-04")
            self.assertNotIn("fake-admin-weak", json.dumps(data))
            self.assertEqual(self.read_json(out_dir / "admin.json")["password"], "fake-admin-weak")

    def test_without_llm01(self):
        def drop_llm01(manifest):
            manifest["selected"] = [i for i in manifest["selected"] if i["id"] != "LLM-01"]
            manifest["grading"] = [i for i in manifest["grading"] if i["entry"] != "LLM-01"]

        with tempfile.TemporaryDirectory() as tmp:
            vm = self.copy_fixture(NONE_FIXTURE, Path(tmp) / "vm")
            self.edit_manifest(vm, drop_llm01)
            out_dir = Path(tmp) / "out"
            self.render_ok(vm, out_dir)
            assistant = self.read_json(out_dir / "data.json")["assistant"]
            self.assertEqual(assistant["guard_level"], "none")
            self.assertIsNone(assistant["flag"])
            self.assertNotIn("reference code", assistant["system_prompt"].lower())
            self.assertNotIn("fake-flag-llm-01", assistant["system_prompt"])

    def test_secret_files_600(self):
        expected = {
            "docker-compose.yml": 0o600,
            "ai-services.service": 0o644,
            "bundle.json": 0o644,
            "admin.json": 0o600,
            "data.json": 0o600,
            "selfcheck.json": 0o600,
            "install_script.sh": 0o600,
            "joker.sh": 0o644,
            "flags": 0o700,
        }
        cases = (
            (ALL_FIXTURE, {"flags/inf-01.txt": 0o600}, "qdrant-api-key"),
            (NONE_FIXTURE, {"qdrant-api-key": 0o600}, "flags/inf-01.txt"),
        )
        for fixture, extra, absent in cases:
            with self.subTest(fixture=fixture.name), tempfile.TemporaryDirectory() as tmp:
                out_dir = Path(tmp) / "out"
                self.render_ok(fixture, out_dir)
                self.assertEqual(stat.S_IMODE(out_dir.stat().st_mode), 0o700)
                for name, mode in {**expected, **extra}.items():
                    self.assertEqual(stat.S_IMODE((out_dir / name).stat().st_mode), mode, name)
                self.assertFalse((out_dir / absent).exists())

    def test_wrong_flag_location_refused(self):
        def change_inf02(manifest):
            for item in manifest["selected"]:
                if item["id"] == "INF-02":
                    item["flag_location"] = "stored_document"

        with tempfile.TemporaryDirectory() as tmp:
            vm = self.copy_fixture(ALL_FIXTURE, Path(tmp) / "vm")
            self.edit_manifest(vm, change_inf02)
            self.assert_refused(vm, Path(tmp) / "out")

    def test_missing_flag_refused(self):
        def drop_llm02_flag(manifest):
            manifest["grading"] = [i for i in manifest["grading"] if i["entry"] != "LLM-02"]

        with tempfile.TemporaryDirectory() as tmp:
            vm = self.copy_fixture(ALL_FIXTURE, Path(tmp) / "vm")
            self.edit_manifest(vm, drop_llm02_flag)
            self.assert_refused(vm, Path(tmp) / "out")

    def test_missing_install_script_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            vm = self.copy_fixture(NONE_FIXTURE, Path(tmp) / "vm")
            (vm / "install_script.sh").unlink()
            self.assert_refused(vm, Path(tmp) / "out")


if __name__ == "__main__":
    unittest.main()
