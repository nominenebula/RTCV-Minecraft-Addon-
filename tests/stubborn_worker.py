"""A worker that ignores "stop" and keeps a child process running: for testing that the
window can still end a stuck task, child included."""
import json
import subprocess
import sys
import time

sys.stdin.readline()
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                         creationflags=0x08000000)
print(json.dumps({"k": "child", "v": child.pid}), flush=True)
for _line in sys.stdin:     # ignore everything, "stop" included
    pass
time.sleep(120)
