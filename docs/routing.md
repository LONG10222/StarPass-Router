# Routing and diagnostics

[Back to StarPass Router](../README.md)

## LuCI controls

The first tab is Game, the second is Accelerator and the third is StarPass. Selecting a tab and enabling a feature are separate actions.

| Label in LuCI | Action |
| --- | --- |
| 游戏模式 / 高级设置 | Game / Advanced settings |
| 一键开启 | Enable Game |
| 加速器模式 | Accelerator |
| 星渡模式 / 开启星渡 | StarPass / Enable StarPass |
| 立即检测 | Repeat the two site checks |
| 换一条可用线路 | Test alternatives and try another route |
| 恢复自动选择 | Release the preferred node |
| 最近检测与切换 | Show the last eight events for this session |
| 验证并更新节点 | Test and apply the selected subscription |
| 开启每日更新 | Enable daily refresh while the dedicated core is running |
| 刷新用量 | Refresh usage counters only |
| 最近设备 | View recent clients by entry route |
| 检查更新 / 一键安装更新 | Check for a release / Install the package pair |

## A typical home setup

The main router at `192.168.50.1` handles Wi-Fi and DHCP. The OpenWrt box at `192.168.50.2` runs StarPass. Reserve `192.168.50.30` for the Portal and `192.168.50.40` for the PS5 on the main router. These are examples. Each client should keep its original IP configuration.

```text
Portal ---- shared :10081 ---- Game (one device) or StarPass (LAN clients)
                               Both off -> direct
PS5 ------- console :10082 --- Xianniu (selected device)
                               Session off or different device -> direct

Portal <------ local Remote Play over the existing LAN ------> PS5
```

Direct means the router makes the outbound connection using its existing routes. It cannot make a site reachable if your ISP cannot reach it. Applications reconnect when an entry changes its exit. If the router itself is offline or you uninstall StarPass, remove the manual proxy on the device.

## Game

Use the standalone core option. The subscription source can be a saved OpenClash subscription even when its service is stopped. StarPass looks for a configured executable, then a compatible binary in `/usr/bin/mihomo` or `/etc/openclash/core/clash_meta`. A fresh install needs an executable for your router CPU.

The listener stays up. A complete external HTTP request or HTTPS CONNECT from the configured client wakes the Game core. Local IP destinations take the direct path. The idle timer counts external client bytes. Other clients on this port stay direct while Game is active.

## Accelerator

The dashboard reads channel counters for the current session. A fresh reply confirms traffic through the channel. It does not measure game latency or prove that a specific packet used it. For a useful comparison, use the same game server and compare in-game latency, jitter and disconnects with acceleration on and off.

The integration is experimental. Paid sessions require an account and may consume time. Stop the session and verify the official pause state before upgrading. The local countdown is an estimate between account refreshes. A reboot does not automatically resume paid acceleration. Device notes and profiles are stored locally by MAC address. The active HTTP route checks the selected IP, so keep its DHCP reservation current.

## StarPass

If OpenClash is stopped, StarPass starts a dedicated manual instance with a separate generated configuration. It leaves the source profile intact and disables TUN, redirect and TProxy ports in that instance. If full OpenClash is already running, its existing policies still apply. The two switches are linked. Turning off StarPass can stop OpenClash. Review your full OpenClash configuration before using it on a network with other clients.

The dedicated rule-mode core can use a default MATCH fallback group. For eligible static selectors, node names determine the order of Hong Kong, Japan and remaining regions. The panel displays a region, group position, protocol and the latest core probe delay. A site-specific rule can take a different path.

Google and YouTube checks run over HTTPS through the shared entry. Each must return 204. A healthy entry is checked about every 30 seconds. The first failure retries after about five seconds, subsequent failures after about 15 seconds. After two failed checks on the same managed route, StarPass tests up to four alternative nodes per round (two for Campus). During recovery a recently verified working exit and the last ten check results help rank eligible candidates. A new selection must pass the shared-entry check or StarPass attempts to restore the previous selection. After about ten minutes a healthy temporary selection tries to return to automatic mode. A failed return check triggers an attempt to restore the previous selection. Failed candidates cool down for two minutes unless every alternative has failed. During a long outage StarPass tries eligible candidates it has yet to check before repeating a batch. Within each region, Hysteria2 takes priority, followed by recent success rate and delay. Other groups retain their own policies.

## Subscription refresh

Use the dedicated StarPass core with one matching HTTPS subscription. The importer supports inline Trojan, Hysteria2, VLESS, VMess and Shadowsocks nodes. It preserves local DNS and routing rules. Profiles using external providers, incompatible groups or unsupported node options require manual review. The download must fit in 5 MiB. A 401 or 403 response requires a subscription check with your provider.

Daily refresh is opt-in. It runs at the next regular health check when due, including after a reboot. Applying a change can reconnect active sessions. If Game uses the same source, its cache is replaced alongside the profile. A successful validation confirms the tested path, not every node or app.

The device panel shows the latest 32 device and route combinations. Totals start with the entry process. Uploads include client request headers. Downloads count bytes forwarded from upstream, including upstream HTTP errors. Local proxy handshakes and error pages are excluded. A reply alone cannot confirm the destination worked. Requests originating from the router address are listed separately. A device note follows the MAC in the current IPv4 neighbor table. It cannot authenticate the client.

## Troubleshooting

| Symptom | First check |
| --- | --- |
| Portal cannot join Wi-Fi | Check wireless association and DHCP first. The proxy only handles requests after the device joins the network. |
| Portal signs in but cannot find the PS5 | Confirm Remote Play is enabled and the access point allows the devices to communicate. |
| PS5 downloads work but a video app fails | Compare app activity with entry traffic. Test the same proxy from another LAN client in StarPass mode. |
| The console port has traffic but there are no channel replies | Confirm the selected device, IP reservation, session and game profile. Direct traffic also counts toward entry totals. |
| Xianniu cannot sign in | Check the saved resolver and LAN DNS. A new profile tries the StarPass resolver, LAN DNS, LAN gateway and finally the local resolver. |
| No update appears | Check the installed package version and access to GitHub. The updater accepts matching official release pairs only. |

From another LAN client in StarPass mode, substitute the actual proxy address:

```sh
curl --noproxy '' --proxy http://192.168.50.2:10081 --max-time 10 \
  -sS -o /dev/null -w '%{http_code}\n' https://www.google.com/generate_204
curl --noproxy '' --proxy http://192.168.50.2:10081 --max-time 10 \
  -sS -o /dev/null -w '%{http_code}\n' https://www.youtube.com/generate_204
```

The two charts show about one minute of traffic through the selected entry. The local and external labels describe destinations. Counters reset when the entry restarts. LAN streams that bypass the proxy never appear here.

## Upgrades and removal

The updater checks this repository's published `starpass-router-vX.Y.Z` releases. It verifies package digests, stages the pair and backs up settings on the router. From 0.5.0 onward, a failed in-app installation or entry check triggers an attempt to reinstall the prior local IPKs. Keep the private backups on the router. The first migration from another repository requires both published IPKs. Manual opkg installs do not launch the in-app rollback worker. Do not mix the source installer and opkg ownership.

Before removing the packages, stop acceleration, turn off the active feature and remove the manual proxies from your clients. Run `opkg remove luci-app-starpass` first. Remove `xianniu-router` only if no other installation needs it. Private configuration and backups may remain on the router.

## Local diagnostics and retries

The shared entry reads the IPv4 prefixes of the OpenWrt interfaces named `lan` and `wifi` about every ten seconds. It compares these with the network admitted by the running listener, without sending any probes. Missing or stale data displays as unknown. This check does not test wireless isolation, firewall rules or device settings. The source count uses the latest 32 traffic rows, excluding the router's own checks and local destinations. One address may represent multiple devices.

Daily refresh runs only while the dedicated core is active. After a temporary download error, the scheduler retries after 15, 30 and 60 minutes, then resumes the daily interval. Authentication errors, TLS verification errors and rejected profiles skip the short retries. Restarting the router clears the schedule kept in temporary storage. A busy installer or policy switch keeps the refresh lock until its work completes.

## Wi-Fi access

The optional permission covers the private IPv4 prefix of a separate, static interface named `wifi` with a single /24 to /30 address. It must be a protected AP, with no upstream default route or overlap with another active network. The router must already be reachable from that subnet. The main listener address stays the same.

Access defaults to off. **放行 Wi-Fi** saves the approved prefix in the router's private StarPass directory. Neither DHCP, DNS nor firewall rules are changed. A missing interface, an open AP or a different prefix stops new Wi-Fi connections at the next check. **撤销 Wi-Fi 授权** clears the saved prefix. Existing connections can finish. This is a subnet rule, not device authentication.

## One-click diagnostics

**一键诊断** runs fixed tests after an authenticated button press. It checks for an IPv4 default route, asks the configured resolver for the PlayStation website address and opens a TCP connection to each listener. The website test uses the shared StarPass proxy if active and direct HTTPS when StarPass is off. The direct check does not start Game or spend accelerator time. A website response cannot confirm account login or gameplay. Google and YouTube checks are skipped when StarPass is off or the proxy is not ready.

The device cards use the configured Game client, the selected console, and the browser's source address. These cards only show traffic observed through the two entries in the last 60 seconds. NAT can merge several clients under one source address.

## Campus policy

Choose 使用校园网策略 on a running dedicated core. 切回地区优先 restores the original regional policy. Both actions reload the private profile, check the shared entry and save the setting only after verification. The subscription, LAN settings and full OpenClash service stay untouched.

The Campus group requires at least two eligible TLS profiles. The certificate checks are still an eligibility filter. A certificate fingerprint does not tell us whether a campus administrator can identify a proxy connection.

The panel compares the configured LAN and Wi-Fi IPv4 subnets with the shared listener's admission policy. It cannot tell whether an individual app uses that listener. A blocked or unknown path receives no protection rating. A rejected proxy request does not establish whether an app retries directly.

| Factor | Points |
| --- | --- |
| Upstream identification | 25 reserved, excluded from the total. The router cannot read the operator's classification or logs. |
| Website exposure | 10 for the encrypted Campus group, 10 if the core's configured website resolvers all use encrypted transports, 10 if there are no explicit DIRECT rules |
| Latency | 30 at zero, decreasing linearly to zero at 800 ms |
| Region | Hong Kong 15, Japan 10, others 0 |

The reported maximum is 75. The website component is shared by all eligible exits. Its scope is limited to admitted requests using this profile. Device DNS, other applications, router DNS and custom rule providers can behave differently. Unknown profile data contributes no points and the panel withholds the total. These scores do not estimate a probability of detection.

The panel uses the last five results for the group's probe URL and takes the median of positive delays. A recent pass qualifies for the shortlist. One or two misses or a mixed history ending in a miss count as intermittent. Three to five misses with no positive sample count as repeated misses. Samples older than six minutes expire. No latency sample means unknown.

Mihomo handles immediate fallback. StarPass checks the higher scoring candidate against Google and YouTube before selection, then verifies both again through the shared entry. After an automatic selection, wait at least three minutes and require a four-point gain before optimizing again. A healthy manual choice takes precedence. Two consecutive entry failures can still trigger recovery.
