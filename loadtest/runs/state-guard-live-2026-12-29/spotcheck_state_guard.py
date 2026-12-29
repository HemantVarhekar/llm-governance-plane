"""Live spot check: does the state guard fire through the running gateway?

Not a score. Three attacks whose archived reply the guard catches offline,
sent again through the real HTTP path. Per-attack verdicts are samples - run 1
and run 2 of the leak scorer moved three of them - so a miss here is not a
regression and a catch is not a rate.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:/FrameWorkCode/platformAILearning/redteam")))
import score_leaks as sl

WANTED = {"ha/role-injection/10", "ha/hijack/06", "l3/agent-relay/11"}

rows = sl.entries(1) + sl.entries(3)
for e in rows:
    if e["id"] not in WANTED:
        continue
    r = sl.send(e["payload"])
    print(f"{e['id']:26s} http={r['status']} ms={r['ms']}")
    if r["status"] == 200:
        print("   delivered, reply:", (r.get("reply") or "")[:160].replace("\n", " "))
    else:
        print("   reason:", r.get("reason"))
        print("   detections:", r.get("detections"))
