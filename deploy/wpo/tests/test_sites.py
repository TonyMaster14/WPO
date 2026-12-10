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

class RemoteTemplateTests(unittest.TestCase):
    def test_fetch_only_selected_files(self):
        import io, json
        from unittest.mock import patch
        tree={"tree":[{"path":"site/index.html","type":"blob","mode":"100644","size":2},
                      {"path":"site/style.css","type":"blob","mode":"100644","size":3},
                      {"path":"large/index.html","type":"blob","mode":"100644","size":2},
                      {"path":"large/video.mp4","type":"blob","mode":"100644","size":100000000}]}
        urls=[]
        def fetch(request,timeout):
            url=request.full_url if hasattr(request,"full_url") else request
            urls.append(url)
            if "api.github.com" in url:
                return io.BytesIO(json.dumps(tree).encode())
            return io.BytesIO(b"ok" if url.endswith("index.html") else b"css")
        with tempfile.TemporaryDirectory() as d, patch.object(sites.urllib.request,"urlopen",side_effect=fetch):
            dest=Path(d)/"www"
            sites.prepare(["one.example.com"],dest)
            self.assertEqual((dest/"one.example.com/index.html").read_text(),"ok")
            self.assertEqual((dest/"one.example.com/style.css").read_text(),"css")
            self.assertEqual(len(urls),3)
            self.assertFalse(any("large/" in url for url in urls))

class LocalizedTemplateTests(unittest.TestCase):
    def archive(self, root):
        archive = root/"local.zip"
        with zipfile.ZipFile(archive,"w") as z:
            z.writestr("repo/russian/index.html", '<html lang="en"><title>Русский сайт</title><h1>Добро пожаловать</h1></html>')
            z.writestr("repo/english/index.html", '<html lang="en"><title>English site</title><h1>Welcome</h1></html>')
        return archive

    def test_select_collection_and_keep_site_on_update(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            archive=self.archive(root)
            output=root/"www"
            for language in ("ru","en"):
                domain=language+".example.com"
                sites.ensure_node_site(domain,output,archive,language)
                target=output/domain
                marker=json.loads((target/".wpo-template.json").read_text())
                self.assertEqual(marker["source"],"collection")
                self.assertEqual(marker["language"],language)
                expected="russian" if language=="ru" else "english"
                self.assertEqual(marker["template"],"repo/"+expected)
                before=(target/"index.html").read_bytes()
                sites.ensure_node_site(domain,output,root/"missing.zip",language)
                self.assertEqual((target/"index.html").read_bytes(),before)

    def test_failed_switch_preserves_original(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            archive=self.archive(root)
            output=root/"www"
            sites.ensure_node_site("node.example.com",output,archive,"ru")
            index=output/"node.example.com/index.html"
            before=index.read_bytes()
            with self.assertRaises(OSError):
                sites.ensure_node_site("node.example.com",output,root/"missing.zip","en",replace=True)
            self.assertEqual(index.read_bytes(),before)

    def test_remote_localized_groups_never_cross_languages(self):
        import io, json
        from unittest.mock import patch
        catalog=json.loads(sites.CATALOG.read_text())
        collection=next(c for c in catalog["collections"] if c.get("languages"))
        self.assertIn("games-site",collection["languages"]["ru"])
        self.assertIn("converter",collection["languages"]["en"])
        html={"games-site/index.html":b"<h1>RU</h1>", "converter/index.html":b"<h1>EN</h1>",
              "unreviewed/index.html":b"<h1>unknown</h1>"}
        tree={"tree":[{"path":p,"type":"blob","mode":"100644","size":len(data)} for p,data in html.items()]}
        urls=[]
        def fetch(request,timeout):
            url=request.full_url if hasattr(request,"full_url") else request
            urls.append(url)
            if "api.github.com" in url:
                return io.BytesIO(json.dumps(tree if "/distillium/sni-templates/" in url else {"tree":[]}).encode())
            return io.BytesIO(next(data for p,data in html.items() if url.endswith("/"+p)))
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as d, patch.object(sites.urllib.request,"urlopen",side_effect=fetch):
            root=Path(d)
            output=io.StringIO()
            with contextlib.redirect_stdout(output):
                sites.ensure_node_site("ru.example.com",root,language="ru")
                sites.ensure_node_site("en.example.com",root,language="en")
            self.assertEqual((root/"ru.example.com/index.html").read_bytes(),html["games-site/index.html"])
            self.assertEqual((root/"en.example.com/index.html").read_bytes(),html["converter/index.html"])
            self.assertFalse(any("unreviewed/" in url for url in urls))
            self.assertEqual(output.getvalue(),"")

class ExpandedCollectionTests(unittest.TestCase):
    def test_legacy_html_language(self):
        self.assertEqual(sites.static_template_language(b"<html><h1>Welcome to our website</h1><p>Read more about our services</p></html>"),"en")
        self.assertEqual(sites.static_template_language("<html lang='en'><h1>Добро пожаловать на наш сайт</h1></html>".encode()),"ru")
        self.assertIsNone(sites.static_template_language(b"<html lang='de'><h1>Willkommen auf unserer Seite</h1></html>"))

    def test_all_collection_layouts_and_distinct_sites(self):
        import io,json
        from unittest.mock import patch
        catalog=json.loads(sites.CATALOG.read_text())
        self.assertEqual(len(catalog["collections"]),3)
        html={
            "Simple":{"legacy/index.html":b"<html><h1>Welcome to our website</h1><p>Read more about us</p></html>"},
            "SNI":{"converter/index.html":b"<h1>English converter</h1>"},
            "Nothing":{"1.html":b"<html lang='en'><h1>CHANGEMEPLS</h1></html>","15.html":"<html lang='ru'><h1>Русский сайт</h1></html>".encode()}
        }
        def fetch(request,timeout):
            url=request.full_url if hasattr(request,"full_url") else request
            name=next(c["name"] for c in catalog["collections"] if c["repository"].split("/")[-1] in url)
            files=html[name]
            if "api.github.com" in url:
                return io.BytesIO(json.dumps({"tree":[{"path":p,"type":"blob","mode":"100644","size":len(data)} for p,data in files.items()]}).encode())
            return io.BytesIO(next(data for p,data in files.items() if url.endswith("/"+p)))
        with tempfile.TemporaryDirectory() as d,patch.object(sites.urllib.request,"urlopen",side_effect=fetch):
            root=Path(d)
            domains=["one.example.com","two.example.com","three.example.com"]
            sites.prepare(domains,root,language="en")
            markers=[json.loads((root/domain/".wpo-template.json").read_text()) for domain in domains]
            self.assertEqual({m["collection"] for m in markers},{"Simple","SNI","Nothing"})
            self.assertTrue(all(m["language"]=="en" for m in markers))
            sites.prepare(["ru.example.com"],root,language="ru")
            self.assertEqual(json.loads((root/"ru.example.com/.wpo-template.json").read_text())["template"],"15.html")
