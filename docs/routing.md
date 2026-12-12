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

Google and YouTube checks run over HTTPS through the shared entry. Each must return 204. A healthy entry is checked about once per minute. Failures retry after about 15 seconds. After two failed checks on the same managed route, StarPass tests up to four alternative nodes per round. A new selection must pass the shared-entry check or StarPass attempts to restore the previous selection. Automatic overrides return to core selection after about ten minutes. Other groups retain their own policies.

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

The updater checks this repository's published `starpass-router-vX.Y.Z` releases. It verifies package digests, stages the pair and backs up settings on the router. A source install or a build from a different repository needs a manual package migration. Do not mix the source installer and opkg ownership.

Before removing the packages, stop acceleration, turn off the active feature and remove the manual proxies from your clients. Run `opkg remove luci-app-starpass` first. Remove `xianniu-router` only if no other installation needs it. Private configuration and backups may remain on the router.
