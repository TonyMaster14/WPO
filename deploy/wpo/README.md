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

## Node information page language

New installations automatically select Russian for a node named Moscow / МСК / Москва / Russia (including common short labels and a Russian flag), or a matching first hostname label. Other nodes use English; the shared domain suffix does not determine the language. Explicit non-Russian flags override hostname inference. No GeoIP lookup or additional prompt is needed. Use `--site-language ru` or `--site-language en` during installation to override the selection. Existing installations retain the saved language during updates. Use the bootstrap with `--set-site-language ru` or `--set-site-language en` to change only the existing node information page and save the choice. This does not change subscription pages, panel language or VPN routing.
