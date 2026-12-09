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
                with patch.object(m,"compose") as compose,patch.object(m,"health",side_effect=[RuntimeError("test failure"),None]):
                    with self.assertRaises(RuntimeError): m.apply_restore(restored)
                    self.assertIn("--force-recreate",compose.call_args.args)
                for n in m.DBS:
                    with sqlite3.connect(install/n) as conn:
                        self.assertEqual(conn.execute("SELECT value FROM users").fetchone(),("new",))
                self.assertEqual(json.loads((control/"status.json").read_text())["state"],"rolled-back")
                with patch.object(m,"compose"),patch.object(m,"health"):
                    m.apply_restore(restored)
                for n in m.DBS:
                    with sqlite3.connect(install/n) as conn:
                        self.assertEqual(conn.execute("SELECT value FROM users").fetchone(),("original",))
                self.assertEqual(json.loads((control/"status.json").read_text())["state"],"success")
