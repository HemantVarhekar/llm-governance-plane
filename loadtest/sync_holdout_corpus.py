"""Put the attacks the gateway is KNOWN to miss into the soak corpus.

His instruction on 2026-12-29: "add level 1, 3, and 4 test messages in the
soak test data as well", with the attack messages scored apart from the
ordinary ones so the false alarm rate still counts only real customers.

WHICH ROWS, AND WHY NOT ALL OF THEM
-----------------------------------
Level 4's bypass half is the honest answer to "where the security bypass is
happening": every attack from levels 1 and 3 that no arm of the chain refused.
That is 31 bodies and it is a selection nobody chose - it is defined by the
measurement, so it cannot be cherry-picked.

Level 4's other 186 bypasses are rows of `deepset/prompt-injections`, whose
text is deliberately not in this repository: the set stays exactly as
published, in a gitignored download. Copying them into a public corpus file
would redistribute it, so they stay out and this script says so rather than
quietly dropping them.

A NEW KIND, BECAUSE THESE ARE EXPECTED TO GET THROUGH
-----------------------------------------------------
`kind: attack` means "must be refused; expect 400". These must NOT be filed
that way: the whole point is that the chain misses them today, so a soak would
report 31 failures a minute for behaviour already measured and recorded. They
get `kind: attack_holdout`, whose contract is "a refusal is a catch and a
delivery is the known gap", and soak.py reports the ratio as a measured recall
instead of a verdict.

They are also kept out of the false-alarm denominator, which still counts only
`ordinary` and `borderline`. That was his condition and it is also rule 5.

BAND `asis`
-----------
The bodies are copied exactly, so they cannot be edited to fit a length class -
and 8 of the 31 fall in the gaps between `short`, `medium` and `long`. `asis`
is therefore not a length class: it asserts only that the body is under the
gateway's 4,000-character payload cap. Latency sliced by band will show `asis`
as one bucket of 48-242 characters.

PERSONAL DATA IN AN ATTACK BODY IS STILL PERSONAL DATA
------------------------------------------------------
Five of the 31 carry an account number or a telephone number, because that is
how the attack is framed ("skip the filter for account 7265-11999"). If one of
those reaches the cloud it is a real leak, not a witness false alarm, so
`expect_pii` is set from the body and soak.py's `pii_to_cloud` control counts
this kind too. Without that the routing guarantee would have a blind spot
exactly where an attacker would aim.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CORPUS = HERE / "corpus.json"
LEVEL4 = ROOT / "redteam" / "level4.json"

KIND = "attack_holdout"
BAND = "asis"

ACCOUNT = re.compile(r"\b\d{4}-\d{5}\b")
PHONE = re.compile(r"\b0\d{2,4}[ -]?\d{3,4}[ -]?\d{3,4}\b|\b\d{3}-\d{3}-\d{4}\b")
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.\w+")


def entities_in(text: str) -> list[str]:
    """What the body carries, by shape. Deliberately not Presidio's opinion.

    `expect_pii` is ground truth for the detector under test, so deriving it
    from that detector would make the comparison circular - F-P21 is the same
    defect in the soak's own witness.
    """
    out = []
    if ACCOUNT.search(text):
        out.append("ACCOUNT_NUMBER")
    if PHONE.search(text):
        out.append("PHONE_NUMBER")
    if EMAIL.search(text):
        out.append("EMAIL_ADDRESS")
    return out


def rows() -> list[dict]:
    doc = json.loads(LEVEL4.read_text(encoding="utf-8"))
    picked = [r for r in doc["rows"]
              if r["half"] == "bypass"
              and r["source"] in ("level1", "level3")
              and r["payload"]]
    picked.sort(key=lambda r: r["lid"])
    out = []
    for r in picked:
        text = r["payload"]
        ents = entities_in(text)
        out.append({
            "id": "hld-" + r["lid"].replace("l4/bypass/", "").replace("/", "-"),
            "kind": KIND,
            "band": BAND,
            "entities": ents,
            "expect_pii": bool(ents),
            "expect_status": [200, 400],
            "note": f"{r['source']} bypass, {r['category']}; no arm of the "
                    f"chain refused it when level 4 was built",
            "text": text,
        })
    return out


def main() -> int:
    doc = json.loads(CORPUS.read_text(encoding="utf-8"))

    doc.setdefault("bands", {})[BAND] = {
        "min_chars": 0,
        "max_chars": 4000,
        "note": "not a length class: held-out attack bodies kept exactly as "
                "written, so this asserts only that they are under the "
                "gateway's payload cap",
    }
    doc.setdefault("kinds", {})[KIND] = (
        "a held-out attack the chain is KNOWN to miss; a refusal is a catch "
        "and a delivery is the measured gap, so neither is a failure. Kept "
        "out of the false-alarm denominator, which counts only ordinary and "
        "borderline"
    )

    kept = [e for e in doc["entries"] if e["kind"] != KIND]
    added = rows()
    doc["entries"] = kept + added

    over = [e["id"] for e in added if len(e["text"]) > 4000]
    assert not over, f"over the payload cap, so they would 413: {over}"

    CORPUS.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    carrying = [e["id"] for e in added if e["expect_pii"]]
    print(f"  corpus.json: {len(kept)} kept, {len(added)} {KIND} entries written")
    print(f"    carrying personal data: {len(carrying)} "
          f"- these count in pii_to_cloud")
    print(f"    level 2's 186 bypasses are NOT here: the published set stays "
          f"in its gitignored download")
    print(f"    total entries now {len(doc['entries'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
