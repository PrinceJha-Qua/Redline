# Hosting the demo

The hosted demo is the same code and the same committed store as a local run, in one container
(`Dockerfile`). Every surface works there: the landing page (`/`), the checker (`/app`), the HTTP API
(`/api/...`) and MCP over HTTP (`/mcp/`), so an agent anywhere can use Redline by URL.

Test it locally first:

```bash
docker build -t redline .
docker run --rm -p 7860:7860 redline        # http://localhost:7860
```

## Hugging Face Spaces (free, recommended)

1. Create a Space at <https://huggingface.co/new-space>: SDK **Docker**, template **Blank**, hardware
   **CPU basic** (free). Name it `redline`.
2. Build the all-cases store once (`make all-cases`), log in, and upload. The script packs the `main` branch plus that file, and writes the Space's
   own README front matter:

```bash
uv tool install huggingface_hub && hf auth login
scripts/deploy_space.sh <your-hf-user>/redline
```

3. In the Space's **Settings → Variables**, add
   `REDLINE_ALLOWED_HOSTS` = `<your-hf-user>-redline.hf.space,<your-hf-user>-redline.hf.space:*`
   so that MCP over HTTP answers on the public host name (it refuses unknown hosts, against DNS
   rebinding).

The Space builds in a few minutes. Then:

- Demo: `https://<your-hf-user>-redline.hf.space`
- MCP: `claude mcp add --transport http redline https://<your-hf-user>-redline.hf.space/mcp/`

## Oracle Cloud Always Free (alternative, 24 GB ARM)

1. Create a Free Tier account. Do **not** upgrade it to Pay As You Go: a Free Tier account runs only
   Always Free resources.
2. Create a compute instance: image Ubuntu 22.04, shape **VM.Standard.A1.Flex** with 4 OCPUs and 24 GB
   (marked "Always Free-eligible"). Save the SSH private key.
3. In the instance's VCN → security list, add ingress rules for TCP 80 and 443 from 0.0.0.0/0.
4. From your machine: `scripts/deploy_oracle.sh ubuntu@<public-ip> <private-key>`. The site is served
   at `https://<ip-with-dashes>.sslip.io` with a free certificate.

Oracle may reclaim an Always Free instance that stays idle (CPU under 20% at the 95th percentile over 7
days); it emails first, and a stopped instance can be restarted.

## Render (alternative)

New → Web Service → connect the GitHub repository → Runtime **Docker**, instance **Free**. Add the
environment variables `PORT=7860` and `REDLINE_ALLOWED_HOSTS=<service>.onrender.com,<service>.onrender.com:*`.
A free Render service sleeps when idle, so the first request after a pause takes about a minute.

## Limits, health and alerts

- **Limits** (`redline/guard.py`): a hosted copy answers 60 checks and 300 lookups a minute from one address, in each of its two
  processes, and runs 3 checks at a time for it. Every copy refuses requests that are too large, and Word files that unpack to too much.
- **Behind another proxy,** set `FORWARDED_ALLOW_IPS` to the proxy's address. Without it every visitor counts as one. Use `*` only if
  nothing but the proxy can reach the port, as in `scripts/deploy_oracle.sh`.
- **Health:** `/healthz` answers 200 only if a known fake is still proved and a known case still verifies.
- **Alerts:** set the repository variable `REDLINE_MONITOR_URL` to the site's address (GitHub: Settings, Secrets and variables, Actions,
  Variables). `.github/workflows/monitor.yml` then asks `/healthz` every 30 minutes, and GitHub emails when it fails.
- **Your own domain:** point its DNS A record at the VM, then run the script with `REDLINE_DOMAIN=example.app` in front.

## What a public deployment exposes

The store is opened read-only, and `what_if_overruled` runs on a copy in
memory, so no request can change the data. Briefs sent to a hosted copy do leave the user's machine:
the landing page says Redline "runs on your machine", which is true of the local install. For real
client documents, run it locally.
