# TradeCore 0.1.0a7

TradeCore is the library shared by KAM Classic (direct execution) and UniTrade (one authenticated local Unix-socket backend). It provides venue integrations, strategy/planning, positions and reporting, browser assets and shared trading contracts. It runs no service and grants no execution authority. `release-tools/` contains the canonical pre-install bootstrap exported with each product; those tools are not in the wheel.

## Use a product, not a separate core installation

After release approval and publication, on a dedicated Debian 12 x86-64 systemd/cgroup-v2 host with Linux 6.12, CPython 3.11, Git and bubblewrap, use one product's README:

```sh
git clone --branch v0.1.0a6 --single-branch https://github.com/amiroo2021/kam.git
cd kam
./install.sh
# Later: ./update.sh
```

For UniTrade, select the same tag when cloning `https://github.com/amiroo2021/unitrade.git` and run the same commands from `unitrade`. The installer selects Telegram `/trade`, WebTrade, WebTrade2 or a combination, and guides local private `.env` setup for exchange credentials, Telegram's allowed operator, passwords and stable session secrets. Never put exchange keys in UniTrade frontend profiles. Use `./release status` and `./release verify` in the product checkout. Do not restart services or replay operations to switch interfaces.

WebTrade and WebTrade2 default to `0.0.0.0:9001` and `0.0.0.0:9009`. Auth is required. Plain HTTP does not encrypt passwords, session cookies or trading requests; HTTPS, VPN or firewall controls are optional. Neither interface exposes the UniTrade backend over TCP. Existing observer-based deployments are not an upgrade path. See the product READMEs for service names, bind overrides and maintenance gates.

## Packaging and rights

The release is pinned by exact wheel SHA-256 in each product manifest. See [release inputs](release-tools/PUBLIC-INPUTS.md), [security](SECURITY.md), [rights](RIGHTS.md) and [notices](notices/).
