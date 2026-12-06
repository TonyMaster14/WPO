import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("sites", Path(__file__).resolve().parents[1] / "prepare-sites.py")
sites = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sites)

class Tests(unittest.TestCase):
    def test_prepare_and_preserve(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            z = root / "templates.zip"
            with zipfile.ZipFile(z, "w") as f:
                f.writestr("repo/a/index.html", "<h1>A</h1>")
                f.writestr("repo/a/style.css", "body{}")
                f.writestr("repo/b/index.html", "<h1>B</h1>")
            dest = root / "www"
            sites.prepare(["one.example.com", "two.example.com"], dest, z)
            a = dest / "one.example.com" / "index.html"
            b = dest / "two.example.com" / "index.html"
            self.assertNotEqual(a.read_text(), b.read_text())
            a.write_text("preserved")
            sites.prepare(["one.example.com"], dest, root / "missing.zip")
            self.assertEqual(a.read_text(), "preserved")
    def test_reject_ip(self):
        for value in ["127.0.0.1", "::1", "../bad", "example.com/"]:
            with self.assertRaises(ValueError):
                sites.domain_name(value)
    def test_reject_zip_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            z = root / "bad.zip"
            with zipfile.ZipFile(z, "w") as f:
                f.writestr("../escape", "bad")
            with self.assertRaises(ValueError):
                sites.prepare(["one.example.com"], root / "www", z)
            self.assertFalse((root / "www/one.example.com").exists())

if __name__ == "__main__":
    unittest.main()

class ArchiveLimitTests(unittest.TestCase):
    def test_large_collection_accepted(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            archive=root/"templates.zip"
            with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
                z.writestr("repo/a/index.html","ok")
                z.writestr("repo/a/asset.bin", b"x"*1024)
            dest=root/"sites"
            with patch.object(sites,"UNPACK_LIMIT",2048), patch.object(sites,"RESERVE",0):
                sites.prepare(["test.example.com"],dest,archive)
            self.assertEqual((dest/"test.example.com/index.html").read_text(),"ok")
            with patch.object(sites,"UNPACK_LIMIT",512):
                with self.assertRaisesRegex(ValueError,"Распакованный архив"):
                    sites.prepare(["other.example.com"],dest,archive)
