"""Renders a run summary into a single self-contained HTML file.

No server required — double-click it, attach it to an email, or host it
as a static file. All the data is inlined at generation time.
"""

import json
from pathlib import Path

TEMPLATE_PATH = Path(__file__).parent / "templates" / "dashboard_template.html"
PLACEHOLDER = "%%RUN_DATA_JSON%%"


def build_dashboard(run_summary: dict, output_path: str) -> str:
    template = TEMPLATE_PATH.read_text()

    # Defensive: if a lead's notes/interest field ever contains the literal
    # string "</script", an unescaped embed would truncate the script block
    # early in the browser. Once leads come from a real CRM instead of a
    # hand-written sample file, this is no longer a hypothetical.
    safe_json = json.dumps(run_summary).replace("</script", "<\\/script")

    html = template.replace(PLACEHOLDER, safe_json)

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html)

    return str(out_path)
