"""26.4 mixed anchor regression cases. Run with python benchmarks/verify_linked_starts.py.

Expected IDs were computed from vanilla RangeOracle264 for villages and
ruined_portals over seeds 0..119 within 704 blocks, joining generated starts
by squared block distance. Seed 24 has a plains village and a snowy village,
but only the snowy village has a nearby portal.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile


def constraint(key, structure, anchor, radius, plains=False):
    row = dict(id=key, structure=structure, mode="mixed",
               within=dict(anchor=anchor, radius=radius))
    if plains:
        row["structure_settings"] = {"style": ["plains"]}
    return row


def verify(scanner, directory):
    village = constraint("v1", "village", "origin", 464)
    portal = constraint("c2", "ruined_portal", "constraint:v1", 240)
    plains_ids = [12, 13, 20, 23, 26, 34, 46, 51, 53, 71, 75, 76, 79, 90, 94, 96]
    cases = [
        ("pair", [village, portal],
         [10, 12, 13, 15, 20, 23, 24, 25, 26, 34, 45, 46, 48, 51, 52, 53, 55,
          69, 71, 75, 76, 78, 79, 90, 94, 96, 97, 100, 105, 106, 113, 114, 118, 119]),
        ("style", [constraint("v1", "village", "origin", 464, True), portal], plains_ids),
        ("fixed", [portal, constraint("v1", "village", "fixed:-64,64", 368)],
         [10, 12, 13, 15, 20, 24, 26, 45, 46, 48, 52, 53, 69, 71, 75, 76, 79,
          96, 97, 100, 105, 106, 113, 114, 118]),
        ("chain", [constraint("v1", "village", "origin", 280), portal,
                   constraint("c3", "village", "constraint:c2", 184, True)],
         [12, 13, 26, 46, 53, 96]),
        ("siblings", [village, portal, constraint("c3", "village", "constraint:v1", 224, True)],
         plains_ids),
    ]
    for name, rows, expected in cases:
        query = dict(version=1, constraints=rows,
                     performance=dict(strict_surrogate="off", candidate_cap_mode="none"))
        output = directory / (name + ".txt")
        result = subprocess.run(
            [scanner, "--mc-version", "26.4", "--scan-mode", "mixed", "--query-json", json.dumps(query),
             "--start", "0", "--count", "120", "--completeness", "exact", "--output-mode", "lift64",
             "--batch-size", "balanced", "--save-txt", output],
            cwd=scanner.parent.parent, capture_output=True, text=True, timeout=150)
        if result.returncode:
            raise RuntimeError(result.stderr)
        actual = sorted(map(int, output.read_text().split()))
        assert actual == expected, (name, expected, actual)
        print(name, len(actual), "matched vanilla")


if __name__ == "__main__":
    default = Path(__file__).resolve().parents[1] / "native/scanner_native.exe"
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(os.environ.get("HELIXSEED_SCANNER", default)).resolve(), Path(tmp))
