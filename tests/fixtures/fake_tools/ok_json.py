import json
import sys
from pathlib import Path

Path("received.txt").write_text(sys.argv[1], encoding="utf-8")
print(json.dumps({"value": sys.argv[1]}))
