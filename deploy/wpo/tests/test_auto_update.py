import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

spec = importlib.util.spec_from_file_location("autoupdate", Path(__file__).resolve().parents[1] / "auto-update.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class AutoUpdateTests(unittest.TestCase):
    def release(self, tag="v1.1.0", **flags):
        return dict(tag_name=tag, assets=[
            dict(name=n, browser_download_url=f"https://github.com/example/WPO/releases/download/{tag}/{n}")
            for n in ("wpo-amd64.gz", "wpo-amd64.gz.sha256")
        ], **flags)

    def test_numeric_version_order(self):
        self.assertEqual(m.validate_release(self.release("v1.10.0"), "example/WPO", "v1.9.9"), "v1.10.0")
        for tag in ("v1.0.0", "v0.9.0", "v1.0.0-rc.1", "wpo-app-"+"a"*40):
            self.assertIsNone(m.validate_release(self.release(tag), "example/WPO", "v1.0.0"))

    def test_draft_and_prerelease(self):
        for flag in ("draft", "prerelease"):
            self.assertIsNone(m.validate_release(self.release(**{flag: True}), "example/WPO", "v1.0.0"))

    def test_missing_or_unexpected_assets(self):
        r = self.release()
        r["assets"].pop()
        with self.assertRaises(RuntimeError):
            m.validate_release(r, "example/WPO", "v1.0.0")
        with self.assertRaises(RuntimeError):
            m.validate_release(self.release(), "another/WPO", "v1.0.0")

    def test_disabled_means_no_network(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            config = root / "config.json"
            fetch = Mock()
            self.assertIsNone(m.check(config, root, fetch))
            config.write_text('{"enabled":false}')
            self.assertIsNone(m.check(config, root, fetch))
            fetch.assert_not_called()

    def test_completed_install_and_matching_mounts(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            config = root / "config.json"
            config.write_text('{"enabled":true,"repository":"example/WPO"}')
            (root / "state.json").write_text("{}")
            (root / "install-stage").write_text("complete")
            mounts = [str(root/"runtime"/"v1.0.0")+":/app/x-ui:ro"]
            services = {"node":{"volumes":mounts}, "panel":{"volumes":mounts}}
            (root/"compose.json").write_text(json.dumps({"services":services}))
            fetch = Mock(return_value=self.release())
            self.assertEqual(m.check(config, root, fetch), "v1.1.0")
            services["panel"] = {"volumes":[str(root/"runtime"/"v1.0.1")+":/app/x-ui:ro"]}
            (root/"compose.json").write_text(json.dumps({"services":services}))
            with self.assertRaises(RuntimeError):
                m.check(config, root, fetch)
