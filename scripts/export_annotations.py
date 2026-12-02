import json
import sys
from pathlib import Path

source = Path(sys.argv[1])
target = Path(sys.argv[2])
target.parent.mkdir(parents=True, exist_ok=True)
with source.open() as i, target.open("w") as o:
    for line in i:
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("annotation_status") == "approved":
            o.write(json.dumps(row, ensure_ascii=False) + "\n")
