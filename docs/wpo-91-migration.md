# WPO v1.0.0 — build 91 migration baseline

Status: preparation only; NOT an installable build or a release.

- Existing WPO UI baseline: b24341828c306ad4a12cd4a08381be156087333d
- New engine: POLESNIESOVETI12/web-panel-proxy v3.0.3, commit 1a89786344ae40b2dd85fb77e08048287511b30f.
- Preserve WPO branding, dashboard, sidebar and Sapphire UI. Keep the upstream MIT notice and third-party notices when incorporating code or assets.
- Replace legacy 3X-UI-derived runtime, protocol management, nodes, users, subscription/QR generation and installer with the new engine. Do not retain the old backend as a required service.
- One installer mode: panel + local node. No separate node installer. Retain the engine's own in-panel node management.
- OpenFlux is experimental upstream; do not claim production reliability without verification.
- Existing Go/React application and deployment scripts are still unchanged in this baseline. Upstream code is checked out only in CI for validation, not installed on a VPS.
- Before a candidate: integrate the UI with the new engine and authenticated API, adapt Sapphire to new subscription data, replace bootstrap and update scripts, audit third-party assets, preserve security boundaries, test clean Ubuntu 24.04 install and each protocol with clients, verify QR import/subscription links, and verify upgrade/rollback or explicitly require fresh install. No migration of old live data is promised without tests.
- This workflow cannot publish releases (read-only permissions); never use the old release workflow for this migration branch.
- Publish only after owner review and actual integration/installation verification.
