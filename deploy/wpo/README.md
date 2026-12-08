# WPO pre-start
Stage for the future WPO installer, runs before starting services.
One command prepares all configured domain web roots, with no choice menu:
`./pre-start.sh panel.example.com fi.example.com`
By default downloads the Simple collection at the pinned revision from catalog.json.
Only use third-party resources where permitted; the collection has no confirmed blanket licence.
An authorized local ZIP can be supplied using --archive. No assets are bundled.
Existing web roots are preserved. Failed extraction exits nonzero; no service is launched.
Output paths are /var/www/wpo/<domain>. Configuring the web server, ACME and the
complete WPO installer is separate work. Do not run the upstream install.sh as a WPO installer.
Tests: python3 -m unittest discover -s tests -v.

## Localized node website templates

The installer chooses an actual site from the pinned SNI collection by language, rather than translating a WPO page. Moscow / MSK / МСК / Russia names, matching hostname labels and the Russian flag select Russian; other nodes select English. The catalog explicitly lists language groups: do not infer language from HTML lang alone because some templates implement their UI in JavaScript. No extra prompt is needed. Only use third-party sites and assets with appropriate permission; upstream licensing has not been verified. A permitted local ZIP can be used via --archive and is filtered by its visible HTML language. Unavailable remote collections on fresh installs use a built-in same-language information page and print a warning.

Ordinary updates preserve the existing site, including old built-in pages. To change it explicitly, use the bootstrap with --set-site-language ru or --set-site-language en (optionally --archive /path/to/authorized.zip). This replaces an old built-in page or switches language; an already installed collection site of the requested language is preserved unless an archive is explicitly provided. A failed switch leaves the existing site and saved language unchanged. The panel, subscription pages and VPN routing are untouched.

## Public subscription domain

The public root of the configured subscription domain serves one randomly chosen original English static site from a dedicated four-template pool. No node name or location is required. Existing public sites (including Лесные заметки) are preserved on routine updates. Personal /sub/, /json/ and /clash/ links and their assets are unchanged. Fresh installs generate the public page automatically. The panel domain retains its normal login interface. To refresh only this public page on an existing panel VPS, run the bootstrap with `--refresh-sub-site`. This rotates the public page to a different English template, validates the served HTTPS content and does not restart containers.

The localized node pool now considers all three pinned collections: Simple (visible HTML language checked at selection time), SNI (explicit language metadata; initial language fixed for the two multilingual bundles), and Nothing (single HTML files, explicit language groups). Incomplete or ambiguous pages are skipped; 503-2 is excluded because it performs an external visitor-IP request. Templates are distinct within one preparation call; separate servers have no shared selection history. Third-party scripts are not installed on the authenticated panel or subscription origins. Existing sites remain unchanged. Third-party licences and browser behavior are not universally verified.
