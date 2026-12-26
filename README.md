# StarPass Router

[![Router checks](https://github.com/LONG10222/StarPass-Router/actions/workflows/router.yml/badge.svg)](https://github.com/LONG10222/StarPass-Router/actions/workflows/router.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**One proxy address for your PlayStation Portal. A separate one for your PS5.**

StarPass runs on an OpenWrt or iStoreOS router alongside your home gateway. Set the HTTP proxy once on each device. From LuCI you can wake Mihomo on demand, switch the shared port to OpenClash, or start a separate Xianniu session for the console.

When you turn a feature off, its listener keeps forwarding requests through the router's default route. Your devices keep their Wi-Fi, gateway and DNS settings.

[Download IPKs](https://github.com/LONG10222/StarPass-Router/releases/latest) · [Setup](#quick-start) · [Routing and diagnostics](docs/routing.md) · [Build](#build-from-source)

## Pick a port

| Device | Example proxy | What to start in LuCI |
| --- | --- | --- |
| PlayStation Portal | `192.168.50.2:10081` | **Game** wakes an independent Mihomo core for the selected device. It sleeps after 60 seconds without external traffic. |
| PS5 | `192.168.50.2:10082` | **Accelerator** sends the selected console's proxy requests through a Xianniu session. Other clients on this port go direct. |
| Phone or laptop | `192.168.50.2:10081` | **StarPass** uses the OpenClash profile for clients on the shared port. |

Game and StarPass share a port. Starting one stops the other. **Game and Accelerator can run together.** Moving from the Accelerator tab to StarPass stops the managed session and requests a pause for paid time.

Local Remote Play traffic still travels between the Portal and PS5 on your LAN. Only applications that honor an HTTP proxy use these ports. A working Store download says nothing about game UDP, voice chat, NAT type or a particular video app.

## Quick start

You need a trusted IPv4 LAN, LuCI with `luci-compat`, `procd`, Python 3.10+ and an **opkg** firmware. The LuCI interface is currently in Chinese. See the [control names](docs/routing.md#luci-controls).

1. Download the two IPKs and `SHA256SUMS` from the [same release](https://github.com/LONG10222/StarPass-Router/releases/latest). Copy all three to a new directory on the router. From that directory run the following as root.

   ```sh
   sha256sum -c SHA256SUMS &&
     opkg install ./xianniu-router_*_all.ipk ./luci-app-starpass_*_all.ipk
   ```

2. Open **Services → StarPass**. Under **Game → Advanced settings**, set the router's LAN address, LAN DNS and the Portal's reserved IPv4 address. Save the settings. Use the addresses shown on your router in place of the examples above.
3. For Game, choose the standalone core and your own HTTPS subscription or an existing OpenClash subscription. Install [Mihomo](https://github.com/MetaCubeX/mihomo/releases) for your CPU if the router has no compatible binary. OpenClash can stay stopped.
4. In the Portal's Wi-Fi settings, enable the manual HTTP proxy. Enter the router address and shared port separately. Start Game and connect to PlayStation services.
5. For PS5 acceleration, enter the accelerator port on the PS5. In Accelerator, sign in with your Xianniu account, select the console, game, region and line, then start the session.

Both packages are required because the accelerator package also provides the HTTP library. You only need a Xianniu account for acceleration. StarPass mode requires [OpenClash](https://github.com/vernesong/OpenClash) with a working local profile. The packages include no subscription, account or proxy core.

## Keep the connection working

In **StarPass**, select **Verify and update nodes** to test a subscription in a temporary loopback core. StarPass keeps the local rules, checks Google and YouTube again through your usual proxy and restores the old files if that check fails. Enable **Daily updates** for unattended refreshes while the dedicated core is active. **Refresh usage** only reads the account counters.

Open **Recent devices** to see how much each client sent and received through a given entry. Router probes have their own row. The console port checks the selected IPv4 address and skips the paid tunnel when the router detects a conflicting MAC address.

## Two ways to reach the router

Clients on the main LAN can use the existing listener address. For a separate, trusted OpenWrt access point, expand **软路由 Wi-Fi** in the dashboard. Confirm the displayed subnet and choose **放行 Wi-Fi**. Both proxy ports update within about 10 seconds. This grants the entire subnet access to the listeners. Keep it off on guest networks. [Requirements and revocation](docs/routing.md#wi-fi-access).

Use **一键诊断** to check the default route, configured DNS, both listeners and PlayStation's public website. When the shared StarPass proxy is running, the diagnostic also checks Google and YouTube through it. The three activity cards show the last minute of traffic seen by the listeners.

## Troubleshoot a drop

Open **网络记录与提醒** on the dashboard. Use **导出记录** to download a JSON file with timestamps, event types, check results and recovery times. Device addresses, destinations and subscription details are excluded. The router keeps the last 100 health changes, line switches and manual diagnostics in RAM until reboot. An outage starts at the first failed StarPass check and ends when both sites pass. Turning StarPass off cancels the timer. A failed check records the local default route when the failure starts. Run **一键诊断** during the outage for a DNS and listener check.

The dashboard flags failed checks, unsuccessful subscription updates and expired or depleted plans. Account warnings depend on the last usage refresh. Click **开启提示音** to hear new alerts while this page is active. No external notification service is required.

## Set a device preference

1. Open **设备策略**. Pick a saved device or send a request through either proxy port to populate the list. Match the MAC shown on the device.
2. Select **跟随入口** (default), **始终直连** (direct), or allow just Game, StarPass or the accelerator. Click **保存策略** and reconnect the app.
3. To remove a preference, save **跟随入口**. Preferences survive a router reboot.

Preferences only narrow existing access for new HTTP proxy connections. A different mode or an inactive service uses the default route. Game still requires the configured client and acceleration still requires the selected console on its own port. Saving a preference never starts a service.

The router looks up the current IPv4 neighbor for each proxied connection. Clients behind another NAT may share an identity. Missing or ambiguous MACs follow the normal port behavior. A randomized MAC may need a new preference. Do not use these preferences as an access control list.

## Check a device in 30 seconds

Open **设备验流** on the relevant tab. Accelerator uses the console selected in Xianniu. Game uses the configured client. In StarPass, open a website through the shared proxy first, then choose its source IP. Use **复制地址** to copy the listener address and port.

1. Tap **30 秒验流**. Once the countdown starts, leave the panel visible and use the device. On a PS5, browse the Store or start a download.
2. Compare uploads and downloads on the proxy and direct routes. Download counters exclude local proxy handshakes and error pages. **等待回包** means only requests have been seen. **转发异常** flags a forwarding error. **鲜牛回包** is a separate counter for the entire accelerator channel. A channel reply on its own cannot identify a game or a client.
3. Use **流量与设备** to compare current rates and totals. Filter by device note, address or route. Zero new bytes can mean the app ignored the HTTP proxy, used another connection or had nothing to transfer.

The panel samples existing counters. It does not start a speed test or change the proxy. Changing the device or route, restarting the listener, hiding the panel or losing samples interrupts the check. If the recent list reaches its 32-row limit the panel skips the test to avoid mistaking old totals for new traffic.

## Check the route

- **Portal** — Open a network service and watch the shared entry's external counters. Leave the Portal idle and run `portalproxy status` to check that the Game core has stopped. Background traffic can reset the timer.
- **PS5** — Browse the Store. Look for fresh replies on the accelerator channel. The chart below it counts all traffic through that port, including direct requests.
- **Access** — The StarPass tab shows the subnets accepted by the shared listener even when the proxy is off. A source IP counts as recent for 60 seconds after traffic on the current route.
- **Campus** — Select the campus policy in the StarPass panel. Review exposure by access network and compare eligible nodes by median latency and region. [Scoring and fallback](docs/routing.md#campus-policy).
- **StarPass** — Check Google and YouTube separately. Two consecutive failed checks on the same managed route can trigger a switch. The panel records the result of the new route's end-to-end check.

[How fallback works, what the counters mean and how to troubleshoot](docs/routing.md)

## Build from source

On a development machine with Python 3.10+, Lua 5.1, Ruby and Node.js:

```sh
git clone https://github.com/LONG10222/StarPass-Router.git
cd StarPass-Router
sh scripts/check.sh
sh scripts/package.sh
```

The package script writes both IPKs and their checksums to `dist/`. Run the checks in a clean checkout. Set `LUA=lua` if your Lua 5.1 executable is named `lua`.

## License

[MIT](LICENSE). StarPass Router is an independent project. PlayStation, OpenClash, Mihomo and Xianniu are separate products and services.
