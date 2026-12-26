# Changelog

## 0.5.6

- Exclude locally generated CONNECT, Continue and error responses from download counts. Show forwarding errors and pending replies separately.
- Discard expired measurements before computing latency and failure counts. Check untried eligible exits first during extended outages.
- Record automatic fallback group changes. Download recent health events as JSON without client identifiers or node names.
- Disable stale device controls while the LuCI status API is unreachable.

## 0.5.5

- Keep 100 recent health events in RAM, including recovery times, switch reasons and manual checks.
- Add per-MAC preferences for new connections on both explicit proxy ports. Saved devices can be configured offline.
- Display connection, quota and expiry warnings in all three workspaces. Sound is opt-in per page.

## 0.5.4

- Add opt-in access for a separate, password-protected Wi-Fi AP on both proxy ports. Check the saved subnet against the active interface every ten seconds.
- Show recent entry activity for the game client, the selected console and the LuCI client.
- Add a one-click route, DNS, listener and site diagnostic. No automatic changes to network settings.
- Verify StarPass every 30 seconds and retry the first failure after five seconds. Use recent results to shortlist recovery candidates.

## 0.5.3

- Compare new proxy and direct bytes for one device over 30 seconds. Show Xianniu replies separately.
- Show per-device upload and download rates and filter recent rows by note, IP or route.
- Jump to common controls on small screens and copy the active HTTP proxy address.
- Offer a manual retry after a failed read and a login refresh after session expiry. Reset observations when the underlying connection changes.

## 0.5.2

- Show shared listener permissions for the LAN and Wi-Fi interfaces even in direct mode.
- Count distinct recent source IPs on the shared route separately from the router's own checks.
- Separate website exposure from unknown upstream classification. Certificate pins no longer add privacy points.
- Serialize node updates and retry temporary download failures after 15, 30 and 60 minutes.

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
