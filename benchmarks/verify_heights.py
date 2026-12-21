"""Regression checks for the Heights dialog's mixed query fields."""
import os
from pathlib import Path
from sys import argv

os.environ.setdefault("HELIXSEED_TEST_VERSION", "26.4")
from verify_modern_starts import VERSION, run_scan


def rule(key, name, radius=464, anchor="origin", **settings):
    return dict(id=key, structure=name, mode="mixed",
                within=dict(anchor=anchor, radius=radius), **settings)


def verify(exe):
    seed, y = (51564531137199, 63) if VERSION == "26.4" else (-987654321008479, 57)
    chest = rule("t", "buried_treasure", 1, "fixed:9,9", target_y=y)
    assert run_scan(exe, [chest], seed, 1) == [seed]
    assert not run_scan(exe, [dict(chest, target_y=y-1)], seed, 1)
    print(VERSION, "exact treasure height passed", flush=True)
    if VERSION != "26.4":
        return
    village = rule("v", "village")
    portal = rule("p", "ruined_portal", level_with="v")
    high = dict(village, target_y=77)
    assert not run_scan(exe, [high, dict(portal, level_tolerance=5)], 24, 1)
    assert run_scan(exe, [dict(portal, level_tolerance=6), high], 24, 1) == [24]
    pair = run_scan(exe, [village, portal], 24, 1, inspect=True)
    assert {p["id"]: p["point"]["y"] for p in pair} == {"v": 71, "p": 71}, pair
    # The portal's X/Z link requires the lower village. A different village
    # must not satisfy the height requirement on its behalf.
    linked = rule("p", "ruined_portal", 240, "constraint:v", level_with="v", level_tolerance=6)
    assert not run_scan(exe, [high, linked], 24, 1)
    other = rule("other", "village", target_y=77, level_with="v")
    assert not run_scan(exe, [village, portal, other], 24, 1)
    assert run_scan(exe, [village, portal, dict(other, level_tolerance=6)], 24, 1) == [24]
    print("Level links, tolerance boundary, shared references and inspection passed")


if __name__ == "__main__":
    verify(Path(argv[1] if len(argv) > 1 else "native/scanner_native.exe").resolve())
