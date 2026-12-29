# Redline Lens (Chrome Extension, Manifest V3)

Marks US case citations on any web page with Redline verdicts:

- **Red underline**: `FABRICATED`
- **Amber wavy underline**: `VERIFIED` (`caution` or `overruled`)
- **Green underline**: `VERIFIED`, with no overruling found
- **Grey dotted underline**: `UNVERIFIABLE`

Hover any marked citation for a card showing the verdict, full reason, and **Open in Redline**.

## Load unpacked

1. Start a local Redline server (`make run` from the repo root, serving on `http://127.0.0.1:8000`).
2. Open `chrome://extensions` (or `brave://extensions`).
3. Enable **Developer mode**.
4. Click **Load unpacked** and select this `extension/` directory.

## Try it

1. Open `extension/test.html` (via `file://` or a local static server; if using `file://`, enable "Allow access to file URLs" in the extension details).
2. Click the **Redline Lens** toolbar icon.
3. Confirm the server URL is `http://127.0.0.1:8000` (or set an optional hosted demo URL and click **Save**).
4. Click **Check this page** (or toggle **Auto-check this site** to re-check streaming replies automatically).

## Privacy

- Nothing is checked until you click **Check this page** or enable **Auto-check this site** for that host.
- No page text is stored anywhere.
- Only visible text chunks (at most 50,000 characters each) are sent to your configured Redline server URL via `POST /api/check` with `{"text": ..., "suggest": false}`.

## Package

From the repo root:

```bash
./scripts/pack_extension.sh
```

This creates `dist/redline-lens.zip`.
