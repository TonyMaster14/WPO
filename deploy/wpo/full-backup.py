#!/usr/bin/env python3
"""Local-only WPO recovery agent. No shell, Docker socket or arbitrary paths exposed."""
import argparse
import contextlib
import fcntl
import hashlib
import http.server
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socketserver
import sqlite3
import stat
import subprocess
import tempfile
import threading
import time
import urllib.request
import urllib.parse
import zipfile

ROOT = Path("/opt/wpo")
CERTS = Path("/etc/letsencrypt")
CONTROL = ROOT / "backup-control"
SOCKET = CONTROL / "agent.sock"
LIMIT = 256 * 1024 * 1024
MAX_FILES = 10000
DBS = ("panel/x-ui.db", "node/x-ui.db")
DOMAINS = ("panel", "node", "sub")
FIXED = ("state.json", "compose.json", "nginx.conf", "credentials", "node-local-credentials")
CERT_NAMES = ("cert.pem", "chain.pem", "fullchain.pem", "privkey.pem")
LOCK = Path("/run/lock/wpo-maintenance.lock")
BUSY = threading.Lock()

def domain_roles(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid WPO domains")
    for name in DOMAINS:
        value = data.get(name)
        if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", value) or "." not in value or ".." in value:
            raise ValueError("Invalid WPO domain")
    if len({data[n] for n in DOMAINS}) != 3:
        raise ValueError("Invalid WPO installation")
    return {name: data[name] for name in DOMAINS}

def state():
    data = json.loads((ROOT / "state.json").read_text())
    domain_roles(data)
    return data

@contextlib.contextmanager
def maintenance():
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def validate_db(path):
    with contextlib.closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("Invalid SQLite database")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"users", "settings", "inbounds"} <= tables:
            raise ValueError("Not a WPO database")

def snapshot_db(source, target):
    if not source.is_file() or source.is_symlink():
        raise ValueError("Missing local database")
    target.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True, timeout=15)) as src:
        with contextlib.closing(sqlite3.connect(target)) as dst:
            src.backup(dst, pages=128, sleep=.05)
            dst.execute("PRAGMA journal_mode=DELETE")
    target.chmod(0o600)
    validate_db(target)

def safe_name(name, domains):
    p = PurePosixPath(name)
    if p.is_absolute() or str(p) != name or any(x in (".", "..") for x in p.parts) or "\\" in name:
        return False
    if name in FIXED or name in DBS:
        return True
    if len(p.parts) >= 3 and p.parts[0] == "sites" and p.parts[1] in domains:
        return all(not x.startswith(".") for x in p.parts[2:])
    if len(p.parts) == 3 and p.parts[0] == "certificates" and p.parts[1] in domains:
        return p.parts[2] in CERT_NAMES
    return False

def copy_regular(source, dest):
    if source.is_symlink() or not source.is_file():
        raise ValueError("Unexpected file in WPO data")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
    dest.chmod(0o600)

def collect(work):
    st = state()
    domains = [st[n] for n in DOMAINS]
    for name in DBS:
        snapshot_db(ROOT / name, work / name)
    for name in FIXED:
        copy_regular(ROOT / name, work / name)
    for domain in domains:
        src = ROOT / "sites" / domain
        if src.exists():
            if src.is_symlink(): raise ValueError("Unexpected site link")
            for path in src.rglob("*"):
                if path.is_symlink(): raise ValueError("Unexpected site link")
                if path.is_file():
                    name = path.relative_to(ROOT).as_posix()
                    if safe_name(name, domains): copy_regular(path, work / name)
        for name in CERT_NAMES:
            source = (CERTS / "live" / domain / name).resolve(strict=True)
            if not source.is_relative_to(CERTS / "archive" / domain):
                raise ValueError("Unexpected certificate path")
            copy_regular(source, work / "certificates" / domain / name)
    return st

def export_archive(output, work):
    st = collect(work)
    files = sorted(p for p in work.rglob("*") if p.is_file())
    if len(files) > MAX_FILES or sum(p.stat().st_size for p in files) > LIMIT:
        raise ValueError("Backup size limit exceeded")
    required = set(DBS + FIXED) | {f"certificates/{st[n]}/{c}" for n in DOMAINS for c in CERT_NAMES}
    required |= {f"sites/{st[n]}/index.html" for n in ("node", "sub")}
    if not required <= {p.relative_to(work).as_posix() for p in files}:
        raise ValueError("Incomplete local installation")
    manifest = {"format": "wpo-full-1", "domains": {n: st[n] for n in DOMAINS},
                "files": {p.relative_to(work).as_posix(): digest(p) for p in files}}
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr("manifest.json", json.dumps(manifest, sort_keys=True))
        for p in files:
            z.write(p, p.relative_to(work).as_posix())

def unpack(source, work, current):
    target_roles = domain_roles(current)
    with zipfile.ZipFile(source) as z:
        infos = z.infolist()
        names = [i.filename for i in infos]
        if len(infos) > MAX_FILES + 1 or len(names) != len(set(names)) or sum(i.file_size for i in infos) > LIMIT:
            raise ValueError("Invalid archive size or duplicate files")
        if "manifest.json" not in names or z.getinfo("manifest.json").file_size > 2 * 1024 * 1024:
            raise ValueError("Missing backup manifest")
        m = json.loads(z.read("manifest.json"))
        if m.get("format") != "wpo-full-1":
            raise ValueError("Unsupported backup format")
        source_roles = domain_roles(m.get("domains"))
        if set(m["domains"]) != set(DOMAINS):
            raise ValueError("Invalid backup domains")
        domains = list(source_roles.values())
        hashes = m.get("files", {})
        if not isinstance(hashes, dict) or set(hashes) != set(names) - {"manifest.json"}:
            raise ValueError("Invalid backup manifest")
        required = set(DBS + FIXED) | {f"certificates/{d}/{n}" for d in domains for n in CERT_NAMES}
        required |= {f"sites/{source_roles[n]}/index.html" for n in ("node", "sub")}
        if not required <= set(hashes): raise ValueError("Incomplete backup")
        for info in infos:
            name = info.filename
            if name == "manifest.json": continue
            if not safe_name(name, domains) or info.is_dir() or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG):
                raise ValueError("Unsafe archive member")
            dest = work / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, dest.open("xb") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)
            dest.chmod(0o600)
            if digest(dest) != hashes[name]: raise ValueError("Backup checksum mismatch")
    saved = json.loads((work / "state.json").read_text())
    if domain_roles(saved) != source_roles: raise ValueError("Backup domain mismatch")
    for name in DBS: validate_db(work / name)
    if source_roles != target_roles:
        migrate_domains(work, source_roles, target_roles)

# Transform only the staged databases and site directories. Source archive
# hashes are verified before any modification. Never install archived TLS
# private keys or privileged configuration. New domains belong to the target.
def rebase_endpoint(value, mapping):
    if not isinstance(value, str): return value
    if value.lower() in mapping: return mapping[value.lower()]
    for old, new in mapping.items():
        prefix = f"/etc/letsencrypt/live/{old}/"
        if value.startswith(prefix) and value[len(prefix):] in CERT_NAMES:
            return f"/etc/letsencrypt/live/{new}/" + value[len(prefix):]
    try:
        parts = urllib.parse.urlsplit(value)
        if parts.scheme in ("https", "http") and parts.hostname in mapping and parts.username is None and parts.password is None:
            host = mapping[parts.hostname]
            if parts.port is not None: host += f":{parts.port}"
            return urllib.parse.urlunsplit((parts.scheme, host, parts.path, parts.query, parts.fragment))
    except ValueError:
        pass
    return value

def rebase_config(value, mapping):
    if isinstance(value, list):
        return [rebase_config(item, mapping) for item in value]
    if not isinstance(value, dict): return value
    out = {}
    for key, item in value.items():
        if key in ("serverName", "address", "host", "certificateFile", "keyFile"):
            out[key] = rebase_endpoint(item, mapping)
        elif key == "serverNames" and isinstance(item, list):
            out[key] = [rebase_endpoint(name, mapping) for name in item]
        else:
            out[key] = rebase_config(item, mapping)
    return out

def migrate_db(path, mapping):
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        # Only known schema columns are allowed; no blanket string replacement
        # of credentials, users, routing-domain lists or subscription IDs.
        for table, fields in (
            ("nodes", ("address",)),
            ("inbounds", ("share_addr", "stream_settings")),
            ("hosts", ("address", "sni")),
            ("settings", ("key", "value")),
        ):
            columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
            if not set(fields) <= columns or "id" not in columns:
                # A database with a different schema is not silently migrated.
                if table == "hosts" and not columns: continue
                if table == "nodes" and not columns: continue
                raise ValueError(f"Unsupported migration schema: {table}")
            if table == "hosts":
                # These fields exist in current WPO, but older snapshots
                # may predate them. Preserve custom hosts and SNI lists.
                fields += tuple(c for c in ("host_header","verify_peer_cert_by_name","snis") if c in columns)
            if table == "settings":
                keys = ("webDomain", "webCertFile", "webKeyFile", "subDomain", "subURI",
                        "subJsonURI", "subClashURI", "subCertFile", "subKeyFile", "xrayTemplateConfig")
                for row_id, key, value in db.execute("SELECT id,key,value FROM settings").fetchall():
                    if key not in keys or not value: continue
                    if key == "xrayTemplateConfig":
                        parsed = json.loads(value)
                        updated = rebase_config(parsed, mapping)
                        new = json.dumps(updated) if updated != parsed else value
                    else: new = rebase_endpoint(value, mapping)
                    if new != value: db.execute("UPDATE settings SET value=? WHERE id=?", (new, row_id))
                continue
            for field in fields:
                for row_id, value in db.execute(f"SELECT id,{field} FROM {table}").fetchall():
                    if not value: continue
                    if field == "stream_settings":
                        parsed = json.loads(value)
                        updated = rebase_config(parsed, mapping)
                        new = json.dumps(updated) if updated != parsed else value
                    elif field == "snis":
                        parsed = json.loads(value)
                        if parsed is None: continue
                        if not isinstance(parsed,list): raise ValueError("Invalid host SNI list")
                        updated = [rebase_endpoint(name,mapping) for name in parsed]
                        new = json.dumps(updated) if updated != parsed else value
                    else: new = rebase_endpoint(value, mapping)
                    if new != value:
                        db.execute(f"UPDATE {table} SET {field}=? WHERE id=?", (new, row_id))
    validate_db(path)

def migrate_domains(work, source_roles, target_roles):
    mapping = {source_roles[role]: target_roles[role] for role in DOMAINS
               if source_roles[role] != target_roles[role]}
    for name in DBS:
        migrate_db(work / name, mapping)
    # Stage all role directories separately, including role swaps, before
    # renaming to destination names. Never copy old certificate directories.
    staged = work / "sites-rebased"
    staged.mkdir()
    for role in DOMAINS:
        old = work / "sites" / source_roles[role]
        if old.exists():
            old.rename(staged / target_roles[role])
    shutil.rmtree(work / "sites")
    staged.rename(work / "sites")
    # Keep the archived initial login metadata consistent with the restored
    # DB. Do not copy archived Nginx, Compose, state.json or TLS private keys.
    credentials = work / "credentials"
    if credentials.exists():
        lines = credentials.read_text().splitlines(keepends=True)
        if lines:
            first = lines[0].rstrip("\r\n")
            lines[0] = rebase_endpoint(first,mapping) + lines[0][len(first):]
            credentials.write_text("".join(lines))
            credentials.chmod(0o600)

def compose(*args):
    subprocess.run(["docker", "compose", "--project-name", "wpo", "-f", str(ROOT / "compose.json"), *args],
                   check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def health():
    for port in (12053, 12054):
        for _ in range(60):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as r:
                    if r.status == 200: break
            except OSError: pass
            time.sleep(1)
        else: raise RuntimeError("Local service did not restart")
    compose("exec", "-T", "nginx", "nginx", "-t")
    # The restored local Reality/TLS profiles must still serve all three
    # HTTPS origins using the fresh installation's trusted certificates.
    current = state()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for role in DOMAINS:
        url = "https://" + current[role] + "/"
        for _ in range(10):
            try:
                with opener.open(url, timeout=5) as response:
                    target = urllib.parse.urlsplit(response.geturl())
                    if response.status == 200 and target.scheme == "https" and target.hostname == current[role]:
                        break
            except OSError:
                pass
            time.sleep(2)
        else:
            raise RuntimeError("Restored HTTPS origin did not pass verification: " + role)

def status(value):
    tmp = CONTROL / ".status.tmp"
    tmp.write_text(json.dumps({"state": value, "time": int(time.time())}))
    tmp.chmod(0o600)
    os.replace(tmp, CONTROL / "status.json")

def apply_restore(work):
    # The destination has already obtained fresh certificates for its domains.
    # Keep its known-good Compose, Nginx and Certbot installation.
    # Archived copies are recovery evidence, never privileged executable input.
    # Restore both databases (identities, keys, subscriptions) and site assets.
    rollback = Path(tempfile.mkdtemp(prefix="restore-", dir=ROOT))
    directories = ("panel", "node", "sites")
    metadata = ("credentials", "node-local-credentials")
    targets = [ROOT / n for n in directories + metadata]
    old = rollback / "old"
    old.mkdir()
    moved = []
    # Persist the recovery location before stopping containers.
    (rollback / "recovery.json").write_text(json.dumps({"targets": [str(p) for p in targets]}))
    try:
        compose("stop", "panel", "node", "nginx")
        for target in targets:
            os.rename(target, old / target.name)
            moved.append(target)
        for name in directories:
            shutil.copytree(work / name, ROOT / name)
        for name in metadata:
            copy_regular(work / name, ROOT / name)
        (ROOT / "sites").chmod(0o755)
        for path in (ROOT / "sites").rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)
        compose("up", "-d", "--pull", "never", "--force-recreate", "node", "panel", "nginx")
        health()
        status("success")
        # Keep the pre-restore data for manual recovery; never overwrite it.
    except Exception:
        try:
            compose("stop", "panel", "node", "nginx")
            for target in moved:
                if target.is_dir(): shutil.rmtree(target)
                elif target.exists(): target.unlink()
                os.rename(old / target.name, target)
            compose("up", "-d", "--pull", "never", "--force-recreate", "node", "panel", "nginx")
            health()
            status("rolled-back")
        except Exception:
            status("recovery-required")
        raise

class Handler(http.server.BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(120)
        super().setup()

    def log_message(self, *args): pass
    def reply(self, code, payload):
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/status":
            try: self.reply(200, json.loads((CONTROL / "status.json").read_text()))
            except FileNotFoundError: self.reply(200, {"state":"idle"})
            return
        if self.path != "/export":
            self.reply(404, {"error":"Unknown operation"})
            return
        if not BUSY.acquire(False):
            self.reply(409, {"error":"WPO maintenance in progress"})
            return
        try:
            with maintenance(), tempfile.TemporaryDirectory(prefix="wpo-export-") as temp:
                temp = Path(temp)
                archive = temp / "backup.zip"
                export_archive(archive, temp / "data")
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(archive.stat().st_size))
                self.end_headers()
                with archive.open("rb") as src: shutil.copyfileobj(src, self.wfile)
        except (BrokenPipeError, ConnectionResetError): pass
        except Exception:
            self.reply(500, {"error":"Full backup failed; check WPO service log"})
        finally: BUSY.release()

    def do_POST(self):
        if self.path != "/restore":
            self.reply(404, {"error":"Unknown operation"})
            return
        if not BUSY.acquire(False):
            self.reply(409, {"error":"WPO maintenance in progress"})
            return
        temp = None
        accepted = False
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= LIMIT: raise ValueError("Invalid upload size")
            temp = Path(tempfile.mkdtemp(prefix="wpo-import-"))
            archive = temp / "upload.zip"
            with archive.open("xb") as f:
                remaining = length
                while remaining:
                    chunk = self.rfile.read(min(remaining, 1024 * 1024))
                    if not chunk: raise ValueError("Truncated upload")
                    f.write(chunk)
                    remaining -= len(chunk)
            with maintenance():
                unpack(archive, temp / "data", state())
                status("restoring")
                self.reply(202, {"state":"restoring"})
                self.wfile.flush()
                accepted = True
                # Host process survives container restart and browser disconnect.
                apply_restore(temp / "data")
        except (ValueError, KeyError, zipfile.BadZipFile, sqlite3.Error):
            if not accepted: self.reply(400, {"error":"Invalid or incompatible WPO backup"})
        except Exception:
            try:
                if not accepted: self.reply(500, {"error":"Restore failed; check WPO service log"})
            except OSError: pass
        finally:
            if temp is not None: shutil.rmtree(temp, ignore_errors=True)
            BUSY.release()

class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

def verify_archive(source, target_roles=None):
    """Validate an off-server ZIP without contacting or modifying a VPS."""
    with zipfile.ZipFile(source) as z:
        if len(z.infolist()) > MAX_FILES + 1 or z.getinfo("manifest.json").file_size > 2 * 1024 * 1024:
            raise ValueError("Invalid archive size")
        manifest=json.loads(z.read("manifest.json"))
        roles=domain_roles(manifest.get("domains"))
    with tempfile.TemporaryDirectory(prefix="wpo-verify-") as directory:
        unpack(source,Path(directory)/"data",target_roles or roles)
    return True


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",type=Path,help="Validate a ZIP locally without starting the backup agent")
    args=parser.parse_args()
    os.umask(0o077)
    if args.verify:
        try:
            verify_archive(args.verify)
        except (OSError,ValueError,TypeError,KeyError,zipfile.BadZipFile,sqlite3.Error):
            parser.exit(1,"Проверка ZIP не пройдена. Архив не изменён.\n")
        print("ZIP проверен: манифест, контрольные суммы и обе базы SQLite корректны.")
        return
    CONTROL.mkdir(mode=0o700, exist_ok=True)
    SOCKET.unlink(missing_ok=True)
    with Server(str(SOCKET), Handler) as server:
        SOCKET.chmod(0o600)
        server.serve_forever()

if __name__ == "__main__":
    main()
