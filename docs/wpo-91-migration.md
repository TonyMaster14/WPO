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

## Internal package stage

The new workflow assembles the pinned engine, subscription patch, original compiled Sapphire and single-mode installer in an internal tarball. It does NOT certify a working release. Existing WPO dashboard and sidebar are still not ported. Upstream tests are still a separate failing baseline. No real VPS smoke test has run. The old bootstrap on main remains unchanged. Remote upgrades are disabled in this internal package until the WPO release/update contract is implemented. Existing 3X-UI data is not automatically migrated.

## Dashboard integration

The WPO React sidebar and original dashboard metric cards are now connected to the Python engine. The authenticated endpoint exposes sampled server metrics only. Engine-native controls remain available in the dashboard and the other tabs still use their native forms; their final WPO visual adaptation and the complete operational tests are not finished. Browser smoke uses a simulated engine response; it does not prove a running VPS installation. The entire upstream baseline remains a release blocker.

## Engine regression triage

The original upstream suite remains unchanged in its own CI job. A second job supplies missing imported modules and helpers to extracted test functions, and updates the CDN test's mocked response header to match the pinned implementation. No failures are suppressed. SSH password type and length are now checked before attempting a connection; explicit host-key confirmation remains mandatory. The old inline SSH setup tests expect a different interface and must not be made to pass by removing fingerprint validation. Real VPS and Happ client validation remain release blockers.

Sapphire now offers an explicit standard and JSON import URL for eligible accounts, retains automatic selection, hides unsupported automatic import on manual-only accounts, and refreshes the actual device list. The native engine forms inherit WPO card and input colors without changing authenticated handlers. External feeds deliberately do not advertise a partial JSON export. Browser and adapter tests are required before promotion.

The regression suite now explicitly adapts the two superseded SSH suites to the dedicated authenticated /ssh-cascade-action endpoint and mandatory verified host keys. The original, unchanged donor baseline still runs independently. The adapted tests retain transaction, rollback, duplicate-address, authentication, CSRF, password redaction, and failure cases, and test that old form requests cannot falsely report success. The test changes are not evidence of live VPN interoperability.

The package job now requires the current-contract engine regression job and existing UI tests, not just compilation. A separate loopback smoke test loads the full patched Python application from the package, uses real signed session cookies, real dashboard/Sapphire markup, real URI and JSON generation, and decodes an actual QR image. Privileged subscription provisioning is still simulated. This is not a clean VPS deployment or a live Happ test; those require a disposable host with working public IP/TLS and client devices.

## Reality-only candidate

The new local connection registry contains one VLESS Reality template followed by Hysteria2 and the other protocols. The previous dual transport proposal is withdrawn. Public TCP/443 is shared by an SNI-aware HAProxy gateway: Reality traffic is sent to the loopback Xray listener, while ordinary HTTPS (including NaiveProxy and ACME) is sent to a private Caddy listener with PROXY metadata. No public 8443 TCP listener. Hysteria2 UDP behavior remains as in the pinned engine. Existing XHTTP deployments are not automatically migrated. The panel-to-panel relay API now advertises a different capability and exchanges Reality public parameters; old nodes cannot be silently mixed into this contract. The original source tests for XHTTP run as a separate reference, and Reality-specific regressions gate the package. Real deployment and end-to-end TLS/ACME testing remain required before calling this stable.
