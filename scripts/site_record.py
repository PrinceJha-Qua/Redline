"""Write web/img/proof-record.png: page one of the proof record for the site's demo brief, as Redline makes it.

    python scripts/site_record.py        # needs pdftoppm (poppler-utils)

Run it again after changing the PDF or the data, so the picture on the landing page stays real output.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from redline import record_pdf, service
    samples = (ROOT / "web" / "samples.js").read_text(encoding="utf-8")
    text = re.search(r'id: "demo".*?text: `(.*?)`', samples, re.S).group(1)
    record = service.make_record(text, name="opposition-brief.docx")
    out = ROOT / "web" / "img" / "proof-record"
    subprocess.run(["pdftoppm", "-r", "110", "-png", "-singlefile", "-f", "1", "-l", "1", "-", str(out)],
                   input=record_pdf.render(record), check=True)
    print(f"{out}.png: {json.dumps(record['summary'])}")


if __name__ == "__main__":
    main()
