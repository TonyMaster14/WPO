# WPO automatic updates

Preparation for the official semantic-versioned repository.

- No panel UI changes. No timer is installed or enabled by the current bootstrap.
- The watcher accepts only stable vMAJOR.MINOR.PATCH releases, checks required asset URLs, compares installed mounts, and rejects mixed versions or incomplete installations.
- Systemd service/timer definitions are provided for migration. Checks run every 15 minutes with a small randomized delay.
- The current watcher is detection-only. It deliberately does not install releases.

Before enabling automatic installation: configure the new repository and pinned release installer; inject release version into the binary; verify binary checksums; implement a durable transactional backup and rollback of database/configuration; coordinate all nodes centrally with health checks and a failure stop; prevent downgrade, repeated failed release attempts and conflicting maintenance. Test both install modes, interruption and rollback on disposable servers. Only then enable the timer by default for new installs. Never enable the preparation timer as a substitute for deployment.

No credentials or destination repository are assumed.
