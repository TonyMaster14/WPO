import importlib.util
import tempfile
import unittest
import sqlite3
import json
import zipfile
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("full_backup", Path(__file__).resolve().parents[1]/"full-backup.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class FullBackupTests(unittest.TestCase):
    def test_sqlite_snapshot_includes_committed_wal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with sqlite3.connect(root/"db") as db:
                db.execute("PRAGMA journal_mode=WAL")
                for name in ("users","settings","inbounds"):
                    db.execute(f"CREATE TABLE {name}(value TEXT)")
                db.execute("INSERT INTO users VALUES ('preserved')")
                db.commit()
                m.snapshot_db(root/"db", root/"copy")
                with sqlite3.connect(root/"copy") as copied:
                    self.assertEqual(copied.execute("SELECT value FROM users").fetchone(),("preserved",))

    def test_archive_paths(self):
        domains = ["panel.example.com","node.example.com","sub.example.com"]
        for name in ("../etc/passwd","/etc/passwd","sites/node.example.com/../../etc/passwd","sites/other.example.com/index.html","runtime/binary","backup-control/agent.sock"):
            self.assertFalse(m.safe_name(name, domains),name)
        self.assertTrue(m.safe_name("node/x-ui.db",domains))
        self.assertTrue(m.safe_name("sites/node.example.com/index.html",domains))
        self.assertTrue(m.safe_name("certificates/node.example.com/privkey.pem",domains))

    def test_reject_wrong_domains_and_incomplete_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            archive=root/"backup.zip"
            domains={"panel":"panel.example.com","node":"node.example.com","sub":"sub.example.com"}
            for saved in ({**domains,"node":"wrong.example.com"},domains):
                with zipfile.ZipFile(archive,"w") as z:
                    z.writestr("manifest.json",json.dumps({"format":"wpo-full-1","domains":saved,"files":{}}))
                with self.assertRaises(ValueError):
                    m.unpack(archive,root/"out",domains)

    def test_migrate_domains_preserves_identity_and_uses_new_endpoints(self):
        old = {"panel":"panel.old.example","node":"node.old.example","sub":"sub.old.example"}
        new = {"panel":"panel.new.example","node":"node.new.example","sub":"sub.new.example"}
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            for role in ("node","sub"):
                site = work/"sites"/old[role]
                site.mkdir(parents=True)
                (site/"index.html").write_text(role)
            for name in m.DBS:
                path = work/name
                path.parent.mkdir()
                with sqlite3.connect(path) as db:
                    db.executescript("""
                    CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT);
                    CREATE TABLE settings(id INTEGER PRIMARY KEY,key TEXT,value TEXT);
                    CREATE TABLE inbounds(id INTEGER PRIMARY KEY,share_addr TEXT,stream_settings TEXT);
                    CREATE TABLE nodes(id INTEGER PRIMARY KEY,address TEXT,api_token TEXT);
                    CREATE TABLE hosts(id INTEGER PRIMARY KEY,address TEXT,sni TEXT,host_header TEXT,snis TEXT,verify_peer_cert_by_name TEXT);
                    """)
                    db.execute("INSERT INTO users VALUES (1,?)",(old["node"],))
                    db.execute("INSERT INTO nodes VALUES (42,?,?)",(old["node"],"keep-token"))
                    db.execute("INSERT INTO nodes VALUES (43,'remote.example','remote-token')")
                    db.execute("INSERT INTO settings VALUES (1,'subURI',?)",("https://"+old["sub"]+"/sub/",))
                    db.execute("INSERT INTO settings VALUES (2,'custom',?)",(old["sub"],))
                    db.execute("INSERT INTO inbounds VALUES (9,?,?)",(old["node"],json.dumps({
                        "tlsSettings":{"serverName":old["node"],"certificates":[
                            {"certificateFile":"/etc/letsencrypt/live/"+old["node"]+"/fullchain.pem"}]},
                        "realitySettings":{"serverNames":[old["node"]],"privateKey":"keep-key"}
                    })))
                    db.execute("INSERT INTO hosts VALUES (1,?,?,?,?,?)",(old["node"],old["node"],old["node"],json.dumps([old["node"],"external.example"]),old["node"]))
            m.migrate_domains(work,old,new)
            for name in m.DBS:
                with sqlite3.connect(work/name) as db:
                    self.assertEqual(db.execute("SELECT * FROM nodes WHERE id=42").fetchone(),(42,new["node"],"keep-token"))
                    self.assertEqual(db.execute("SELECT address FROM nodes WHERE id=43").fetchone(),("remote.example",))
                    self.assertEqual(db.execute("SELECT username FROM users").fetchone(),(old["node"],))
                    self.assertEqual(db.execute("SELECT value FROM settings WHERE id=1").fetchone(),("https://"+new["sub"]+"/sub/",))
                    self.assertEqual(db.execute("SELECT value FROM settings WHERE id=2").fetchone(),(old["sub"],))
                    stream=json.loads(db.execute("SELECT stream_settings FROM inbounds").fetchone()[0])
                    self.assertEqual(stream["tlsSettings"]["serverName"],new["node"])
                    self.assertEqual(stream["tlsSettings"]["certificates"][0]["certificateFile"],"/etc/letsencrypt/live/"+new["node"]+"/fullchain.pem")
                    self.assertEqual(stream["realitySettings"]["serverNames"],[new["node"]])
                    self.assertEqual(stream["realitySettings"]["privateKey"],"keep-key")
                    self.assertEqual(db.execute("SELECT address,sni,host_header,verify_peer_cert_by_name FROM hosts").fetchone(),(new["node"],)*4)
                    self.assertEqual(json.loads(db.execute("SELECT snis FROM hosts").fetchone()[0]),[new["node"],"external.example"])
            self.assertEqual((work/"sites"/new["node"]/"index.html").read_text(),"node")
            self.assertEqual((work/"sites"/new["sub"]/"index.html").read_text(),"sub")
            self.assertFalse((work/"sites"/old["node"]).exists())
            self.assertEqual(m.rebase_endpoint("https://"+old["sub"]+".unrelated.example/sub/",{old["sub"]:new["sub"]}),"https://"+old["sub"]+".unrelated.example/sub/")

    def test_legacy_archive_with_new_roles(self):
        old = {"panel":"panel.old.example","node":"node.old.example","sub":"sub.old.example"}
        new = {"panel":"panel.new.example","node":"node.new.example","sub":"sub.new.example"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            source=root/"source"
            source.mkdir()
            for name in m.FIXED:
                (source/name).write_text(json.dumps(old) if name=="state.json" else "metadata")
            (source/"credentials").write_text("https://"+old["panel"]+"\nadmin\nkeep-password\n")
            for role in m.DOMAINS:
                cert=source/"certificates"/old[role]
                cert.mkdir(parents=True)
                for name in m.CERT_NAMES: (cert/name).write_text("old-cert")
            for role in ("node","sub"):
                site=source/"sites"/old[role]
                site.mkdir(parents=True)
                (site/"index.html").write_text(role)
            for name in m.DBS:
                path=source/name
                path.parent.mkdir()
                with sqlite3.connect(path) as db:
                    db.executescript("""
                    CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT);
                    CREATE TABLE settings(id INTEGER PRIMARY KEY,key TEXT,value TEXT);
                    CREATE TABLE inbounds(id INTEGER PRIMARY KEY,share_addr TEXT,stream_settings TEXT);
                    """)
                    db.execute("INSERT INTO users VALUES (1,'keep-user')")
                    db.execute("INSERT INTO settings VALUES (1,'subDomain',?)",(old["sub"],))
                    db.execute("INSERT INTO settings VALUES (2,'wpoCascadeRequest',?)",(json.dumps({"entryId":2,"exitId":1,"domains":[],"block":False}),))
                    db.execute("INSERT INTO inbounds VALUES (9,?,?)",(old["node"],json.dumps({"serverNames":[old["node"]]})))
            files={p.relative_to(source).as_posix():m.digest(p) for p in source.rglob("*") if p.is_file()}
            manifest={"format":"wpo-full-1","domains":old,"files":files}
            archive=root/"backup.zip"
            with zipfile.ZipFile(archive,"w") as z:
                z.writestr("manifest.json",json.dumps(manifest))
                for path in files: z.write(source/path,path)
            self.assertTrue(m.verify_archive(archive))
            self.assertTrue(m.verify_archive(archive,new))
            staged=root/"staged"
            m.unpack(archive,staged,new)
            for name in m.DBS:
                with sqlite3.connect(staged/name) as db:
                    self.assertEqual(db.execute("SELECT username FROM users").fetchone(),("keep-user",))
                    self.assertEqual(db.execute("SELECT value FROM settings WHERE key='subDomain'").fetchone(),(new["sub"],))
                    self.assertEqual(json.loads(db.execute("SELECT value FROM settings WHERE key='wpoCascadeRequest'").fetchone()[0]),{"entryId":2,"exitId":1,"domains":[],"block":False})
                    self.assertEqual(db.execute("SELECT share_addr FROM inbounds").fetchone(),(new["node"],))
            self.assertEqual((staged/"sites"/new["node"]/"index.html").read_text(),"node")
            self.assertEqual((staged/"credentials").read_text(),"https://"+new["panel"]+"\nadmin\nkeep-password\n")
            self.assertFalse((staged/"certificates"/new["node"]).exists())
            # Migration must not alter the original archive or weaken checks.
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(json.loads(z.read("manifest.json")),manifest)
            manifest["files"]["node/x-ui.db"]="0"*64
            with zipfile.ZipFile(archive,"w") as z:
                z.writestr("manifest.json",json.dumps(manifest))
                for path in files: z.write(source/path,path)
            with self.assertRaisesRegex(ValueError,"checksum"):
                m.unpack(archive,root/"bad",new)
            with self.assertRaisesRegex(ValueError,"checksum"):
                m.verify_archive(archive)

    def test_roundtrip_and_rollback(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            install=root/"wpo"
            install.mkdir()
            domains={"panel":"panel.example.com","node":"node.example.com","sub":"sub.example.com"}
            certs=root/"certs"
            for d in domains.values():
                live=certs/"live"/d
                archive=certs/"archive"/d
                live.mkdir(parents=True)
                archive.mkdir(parents=True)
                for name in m.CERT_NAMES:
                    (archive/name).write_text("certificate")
                    (live/name).symlink_to(archive/name)
            for name in m.FIXED:
                (install/name).write_text(json.dumps(domains) if name=="state.json" else "metadata")
            for n in ("node","sub"):
                site=install/"sites"/domains[n]
                site.mkdir(parents=True)
                (site/"index.html").write_text("old-site")
            for n in m.DBS:
                db=install/n
                db.parent.mkdir()
                with sqlite3.connect(db) as conn:
                    for table in ("users","settings","inbounds"):
                        conn.execute(f"CREATE TABLE {table}(value TEXT)")
                    conn.execute("INSERT INTO users VALUES ('original')")
            control=install/"backup-control"
            control.mkdir()
            with patch.object(m,"ROOT",install),patch.object(m,"CERTS",certs),patch.object(m,"CONTROL",control):
                output=root/"full.zip"
                m.export_archive(output,root/"snapshot")
                restored=root/"restore"
                m.unpack(output,restored,domains)
                for n in m.DBS:
                    with sqlite3.connect(install/n) as conn:
                        conn.execute("UPDATE users SET value='new'")
                (install/"credentials").write_text("fresh metadata")
                with patch.object(m,"compose") as compose,patch.object(m,"health",side_effect=[RuntimeError("test failure"),None]):
                    with self.assertRaises(RuntimeError): m.apply_restore(restored)
                    self.assertIn("--force-recreate",compose.call_args.args)
                for n in m.DBS:
                    with sqlite3.connect(install/n) as conn:
                        self.assertEqual(conn.execute("SELECT value FROM users").fetchone(),("new",))
                self.assertEqual(json.loads((control/"status.json").read_text())["state"],"rolled-back")
                self.assertEqual((install/"credentials").read_text(),"fresh metadata")
                with patch.object(m,"compose"),patch.object(m,"health"):
                    m.apply_restore(restored)
                for n in m.DBS:
                    with sqlite3.connect(install/n) as conn:
                        self.assertEqual(conn.execute("SELECT value FROM users").fetchone(),("original",))
                self.assertEqual(json.loads((control/"status.json").read_text())["state"],"success")
                self.assertEqual((install/"credentials").read_text(),"metadata")
