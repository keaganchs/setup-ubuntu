#!/usr/bin/env bash
# requires-sudo
# openconnect + ocproxy -- the work VPN as a SOCKS proxy for chosen ssh hosts
# only; the `vpn` function in bash/functions.sh drives them. netcat-openbsd is
# the `nc` with SOCKS support (-X / -x) their ProxyCommand uses.
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../lib/common.sh"

apt_install openconnect ocproxy netcat-openbsd
