# Changelog

## 0.5.1

- Add an optional Campus group with TLS eligibility, weighted routing and a five-node shortlist.
- Separate recent passes, intermittent results, repeated failures and missing samples by probe URL.
- Ignore repeated client notices when counting subscription candidates.

## 0.5.0

- Prefer Hysteria2 within each region and retry a known working exit when releasing a temporary selection fails.
- Test inline subscription updates on loopback before applying them. Preserve local rules and support daily refreshes.
- Handle idle poll intervals during downloads on iStoreOS.
- Break down traffic by device and route, with a separate row for router requests.
- Verify the installed pair and the active proxy entry. Attempt to reinstall private recovery packages on failure.
- Pair with xianniu-router 0.5.3 and check the selected device against the router's neighbor table.

## 0.4.4

- First standalone router distribution, paired with xianniu-router 0.5.2.
- Limit the accelerator entry to the selected device. Other clients on that port use the direct route.
- Resolve the initial accelerator DNS from local settings and preserve an explicitly saved resolver.
- Start the connectivity monitor when the first proxy entry is configured after installation.
- Keep the Game and StarPass shared entry, the separate console port, two-site health checks and the mobile LuCI traffic panel.
