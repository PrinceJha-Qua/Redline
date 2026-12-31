#!/usr/bin/env bash
# Deploy Redline to any Ubuntu VM (Azure, Oracle Cloud, Google Cloud, AWS), with HTTPS.
#
#   scripts/deploy_oracle.sh ubuntu@<public-ip> ~/.ssh/oracle_key [ref]
#
# Ships the `main` branch (never a private working branch) plus the all-cases file (or store), builds the Docker
# image on the VM, and serves it at https://<ip-with-dashes>.sslip.io through Caddy (free certificate,
# no domain to buy). Re-run it to update. Needs ports 80 and 443 open in the VCN security list.
set -euo pipefail
HOST="${1:?usage: $0 ubuntu@IP KEY [ref]}"; KEY="${2:?ssh key path}"; REF="${3:-main}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STORE=data/lookup/redline-us-all.sqlite                         # small memory: `make lookup`
[ -f "$ROOT/$STORE" ] || STORE=data/packs/redline-us-all-hybrid   # needs 6 GB of memory
[ -e "$ROOT/$STORE" ] || { echo "Missing $ROOT/$STORE: build it with make all-cases, then make lookup" >&2; exit 1; }
IP="${HOST#*@}"; DOMAIN="${IP//./-}.sslip.io"
SSH=(ssh -i "$KEY" -o StrictHostKeyChecking=accept-new "$HOST")

tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
git -C "$ROOT" archive "$REF" | tar -x -C "$tmp"
rm -rf "$tmp/AGENTS.md" "$tmp/docs/handoff" "$tmp/docs/SCALING.md"   # private notes never ship
mkdir -p "$tmp/$(dirname $STORE)" && cp -rL "$ROOT/$STORE" "$tmp/$STORE"
[ -d "$ROOT/data/directory" ] && cp -rL "$ROOT/data/directory" "$tmp/data/"  # parallel, Westlaw and Lexis citations (1.7 GB)

echo "== preparing the VM (Docker, firewall)"
"${SSH[@]}" 'set -e
  if ! command -v docker >/dev/null; then sudo apt-get update -qq && sudo apt-get install -y -qq docker.io rsync; fi
  sudo systemctl enable --now docker
  # Oracle Ubuntu images reject inbound traffic in iptables besides SSH: allow HTTP and HTTPS.
  for p in 80 443; do sudo iptables -C INPUT -p tcp --dport $p -j ACCEPT 2>/dev/null || sudo iptables -I INPUT -p tcp --dport $p -j ACCEPT; done
  sudo sh -c "command -v netfilter-persistent >/dev/null && netfilter-persistent save || true"
  mkdir -p ~/redline'

echo "== copying code and store (about 700 MB the first time)"
if command -v rsync >/dev/null; then
  rsync -az --delete -e "ssh -i $KEY" "$tmp/" "$HOST:redline/"
else  # no rsync here: stream a tar archive over ssh
  tar -C "$tmp" -czf - . | "${SSH[@]}" 'rm -rf ~/redline && mkdir -p ~/redline && tar -xzf - -C ~/redline'
fi

echo "== building and starting"
"${SSH[@]}" "set -e; cd ~/redline
  sudo docker build -q -t redline . >/dev/null
  sudo docker rm -f redline caddy >/dev/null 2>&1 || true
  sudo docker run -d --name redline --restart unless-stopped -p 127.0.0.1:7860:7860 \
    -e REDLINE_HOSTED=1 -e REDLINE_PUBLIC_URL='https://$DOMAIN' -e REDLINE_ALLOWED_HOSTS='$DOMAIN,$DOMAIN:*' redline >/dev/null
  sudo docker run -d --name caddy --restart unless-stopped --network host -v caddy_data:/data \
    caddy:2 caddy reverse-proxy --from '$DOMAIN' --to 127.0.0.1:7860 >/dev/null"

echo "== waiting for the store to load (about 30-60 s)"
for i in $(seq 60); do curl -sf "https://$DOMAIN/api/coverage" >/dev/null && break; sleep 5; done
curl -sf "https://$DOMAIN/api/coverage" | head -c 120; echo
echo "Live: https://$DOMAIN    MCP: claude mcp add --transport http redline https://$DOMAIN/mcp/"
