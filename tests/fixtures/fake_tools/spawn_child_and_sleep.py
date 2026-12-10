import json
import os
import subprocess
import sys
import time
from pathlib import Path

child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
Path("pids.json").write_text(json.dumps([os.getpid(), child.pid]), encoding="utf-8")
if sys.argv[1] == "exit-parent":
    time.sleep(0.3)
    sys.exit(0)
try:
    time.sleep(60)
finally:
    child.kill()
    child.wait()
