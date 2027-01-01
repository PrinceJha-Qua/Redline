#!/usr/bin/env bash
# Deploy Redline to any Ubuntu VM (Azure, Oracle Cloud, Google Cloud, AWS), with HTTPS.
#
#   scripts/deploy_oracle.sh ubuntu@<public-ip> ~/.ssh/oracle_key [ref]
#
# Ships the `main` branch (never a private working branch) plus the all-cases store builds the Docker
# image on the VM, and serves it at https://<ip-with-dashes>.sslip.io through Caddy (free certificate,
# no domain to buy), or at REDLINE_DOMAIN once its DNS record points to the VM. If the new version does not answer a known
# check correctly, the old one is started again. Re-run it to update. Needs ports 80 and 443 open in the VCN security list.
set -euo pipefail
HOST="${1:?usage: $0 ubuntu@IP KEY [ref]}"; KEY="${2:?ssh key path}"; REF="${3:-main}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STORE=data/redline-us-all.sqlite
[ -e "$ROOT/$STORE" ] || { echo "Missing $ROOT/$STORE: build it with make all-cases" >&2; exit 1; }
for f in citations.sqlite lawsuits.sqlite; do
  [ -e "$ROOT/data/directory/$f" ] || [ "${REDLINE_NO_DIRECTORY:-}" = 1 ] || {
    echo "Missing data/directory/$f: without it Redline can check 68% of what judges cite, not 90%." >&2
    echo "Build it with make directory, or set REDLINE_NO_DIRECTORY=1 to deploy without it." >&2; exit 1; }
done
IP="${HOST#*@}"; DOMAIN="${REDLINE_DOMAIN:-${IP//./-}.sslip.io}"
SSH=(ssh -i "$KEY" -o StrictHostKeyChecking=accept-new "$HOST")

tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
git -C "$ROOT" archive "$REF" | tar -x -C "$tmp"
rm -rf "$tmp/AGENTS.md" "$tmp/docs/handoff" "$tmp/docs/SCALING.md"   # private notes never ship
mkdir -p "$tmp/$(dirname $STORE)" && cp -L "$ROOT/$STORE" "$tmp/$STORE"
cp -rL "$ROOT/data/directory" "$tmp/data/" 2>/dev/null || true  # parallel, Westlaw and Lexis citations (1.7 GB)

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

echo "== building, then replacing the running version"
"${SSH[@]}" "DOMAIN='$DOMAIN' bash -s" <<'REMOTE'
set -euo pipefail
cd ~/redline
start() {  # only Caddy, on this machine, can reach the port, so the visitor's address it passes on can be trusted
  sudo docker rm -f redline >/dev/null 2>&1 || true
  sudo docker run -d --name redline --restart unless-stopped -p 127.0.0.1:7860:7860 \
    --log-opt max-size=10m --log-opt max-file=3 \
    -e REDLINE_HOSTED=1 -e REDLINE_PUBLIC_URL="https://$DOMAIN" -e REDLINE_ALLOWED_HOSTS="$DOMAIN,$DOMAIN:*" \
    -e FORWARDED_ALLOW_IPS='*' "$1" >/dev/null
}
old="$(sudo docker inspect -f '{{.Image}}' redline 2>/dev/null || true)"
sudo docker build -q -t redline . >/dev/null
start redline
ok=; for i in $(seq 30); do curl -sf -m 10 http://127.0.0.1:7860/healthz >/dev/null && { ok=1; break; }; sleep 2; done
if [ -z "$ok" ]; then
  echo "The new version does not answer correctly. Its log:" >&2; sudo docker logs --tail 30 redline >&2
  if [ -n "$old" ]; then start "$old"; echo "The version that was running before is back." >&2; fi
  exit 1
fi
sudo docker rm -f caddy >/dev/null 2>&1 || true
sudo docker run -d --name caddy --restart unless-stopped --network host -v caddy_data:/data \
  --log-opt max-size=10m --log-opt max-file=3 -e DOMAIN="$DOMAIN" \
  -v "$HOME/redline/scripts/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2 >/dev/null
REMOTE

echo "== waiting for it to answer"
for i in $(seq 60); do curl -sf "https://$DOMAIN/healthz" >/dev/null && break; sleep 5; done
curl -sf "https://$DOMAIN/healthz"; echo
echo "Live: https://$DOMAIN    MCP: claude mcp add --transport http redline https://$DOMAIN/mcp/"
