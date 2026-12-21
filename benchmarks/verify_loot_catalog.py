"""Check valid item sets and invalid combinations without generating a world."""
import argparse
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
TABLES = json.loads((ROOT / "ui-ts/src/shared/loot-items.json").read_text())


def check(scanner, version, structure, dimension, source, items, invalid=None):
    query = dict(version=1, constraints=[dict(id="a", structure=structure, mode="placement",
                 dimension=dimension, within=dict(anchor="fixed:157,157", radius=1))],
                 loot_filters=[dict(constraint="a", structure=source,
                                    required={"minecraft:"+item: 1 for item in items})],
                 performance=dict(strict_surrogate="off", candidate_cap_mode="none"))
    run = subprocess.run([scanner, "--mc-version", version, "--query-json", json.dumps(query),
                          "--scan-mode", "mixed", "--start", "0", "--count", "1",
                          "--completeness", "approximate" if version == "26.2" else "exact", "--max-print", "1"], cwd=scanner.parent.parent,
                         text=True, capture_output=True, timeout=60)
    if invalid is None:
        assert run.returncode == 0, (structure, run.stderr[-700:])
    else:
        assert run.returncode != 0 and invalid in run.stderr, (structure, invalid, run.stderr[-700:])


def verify(scanner):
    for structure, source, wrong in [("village","village_weaponsmith","emerald"),
                                     ("ruined_portal","ruined_portal","diamond"),
                                     ("ruined_portal_nether","ruined_portal","diamond"),
                                     ("desert_pyramid","desert_pyramid","book"),
                                     ("buried_treasure","buried_treasure","lodestone"),
                                     ("shipwreck","shipwreck","obsidian")]:
        dim = "nether" if structure.endswith("_nether") else "overworld"
        valid = TABLES["modern"][source]
        check(scanner, "26.4", structure, dim, "auto", valid)
        check(scanner, "26.4", structure, dim, "auto", [valid[0],wrong], wrong)
        print(structure, len(valid), "items accepted, rejected", wrong, flush=True)
    check(scanner, "26.3", "village", "overworld", "blacksmith", ["flint"], "flint")
    check(scanner, "26.4", "ruined_portal", "overworld", "ruined_portal_nether", ["flint"], "nether")
    check(scanner, "26.2", "village", "overworld", "blacksmith", ["emerald"], "emerald")
    check(scanner, "26.2", "shipwreck", "overworld", "shipwreck", ["iron_ingot"], "Unsupported loot")
    print("Dimension, alias and version checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, default=ROOT / "native/scanner_native.exe")
    verify(parser.parse_args().scanner.resolve())
