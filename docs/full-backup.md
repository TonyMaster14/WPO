# Full WPO backup

The manual ZIP export uses a root-owned local Unix socket service mounted only in the panel. It captures SQLite online backups of the central panel and the local node, site assets, installation metadata, Compose/Nginx configuration and copies of the three active TLS certificate chains and keys. No Docker images, binaries, or remote VPS files are included. The two DB snapshots are individually consistent, not a distributed atomic snapshot. Avoid editing users or nodes during export.

Restore requires a trusted archive and an installed panel + node with the same domains. It validates file types, paths, checksums, size, and databases before replacing the two local databases and sites. Fresh target certificates, current generated Compose/Nginx files and installed release are retained deliberately; archived copies are not executed or installed automatically. The original databases and sites are kept in /opt/wpo/restore-* and a failed service startup attempts rollback. Consult /opt/wpo/backup-control/status.json for outcome. Existing .db import remains separate. Remote nodes must already exist and retain their original keys and data. A fresh remote VPS needs separate restoration.

The ZIP contains credentials and private keys and is not encrypted. Store offline and never send it to untrusted services. No Telegram backup or schedule is added.

The restore forces container recreation after directory replacement so Docker uses the restored mounts. Archive limits: 256 MiB uncompressed and 10,000 files. The archive is not a full OS image; fresh infrastructure and certificates are intentionally preserved. Check the recovery status after restoring.
