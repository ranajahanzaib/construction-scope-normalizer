import json
import sys
from collections import Counter
from pathlib import Path

rows = [json.loads(x) for x in Path(sys.argv[1]).read_text().splitlines() if x.strip()]
texts = [r.get("original_description", "") for r in rows]
print(
    json.dumps(
        {
            "records": len(rows),
            "municipalities": dict(
                Counter(r.get("municipality_id", "unknown") for r in rows)
            ),
            "missing_description": sum(not x.strip() for x in texts),
            "description_coverage": sum(bool(x.strip()) for x in texts) / len(rows)
            if rows
            else None,
            "duplicate_content_hashes": len(rows)
            - len({r.get("content_hash") for r in rows}),
        },
        indent=2,
    )
)
