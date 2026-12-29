"""Renders a run summary into a single self-contained HTML file.

No server required — double-click it, attach it to an email, or host it
as a static file. All the data is inlined at generation time.
"""

import json
from pathlib import Path
import re

TEMPLATE_PATH = Path(__file__).parent / "templates" / "dashboard_template.html"
PLACEHOLDER = "%%RUN_DATA_JSON%%"


def safe_embed_json(data: dict) -> str:
    """Serialize data safely for inline embedding inside a <script> block."""
    raw = json.dumps(data)
    # Case-insensitive escape so </script, </SCRIPT, or </Script can never close the tag.
    escaped = re.sub(r"</script", r"<\/script", raw, flags=re.IGNORECASE)
    # Escape JS line separators that break older parsers.
    return escaped.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def build_dashboard(run_summary: dict, output_path: str) -> str:
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    html = template.replace(PLACEHOLDER, safe_embed_json(run_summary))

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")

    return str(out_path)
