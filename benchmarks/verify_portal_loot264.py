"""Verify the CUDA portal chest filter against RangeOracle264's live loot tables.

Use -Dhelix.testPortalLoot=true with the 26.4 oracle and save each run to
portal-<start>-<count>-<radius>.log. Keep the radius below 256 as this test
compares one placement per seed. The underlying oracle uses registry order
and vanilla's world-generation RNG and loot table, without decorating chunks.
"""
import argparse
from collections import Counter
from pathlib import Path
import tempfile

from verify_buildings264 import run, query

ITEMS = """obsidian flint iron_nugget flint_and_steel fire_charge golden_apple gold_nugget
golden_sword golden_axe golden_hoe golden_shovel golden_pickaxe golden_boots
golden_chestplate golden_helmet golden_leggings glistering_melon_slice golden_horse_armor
light_weighted_pressure_plate golden_carrot clock gold_ingot bell enchanted_golden_apple
gold_block lodestone""".split()


def scan_portals(scanner, tmp, log):
    first, count, radius = map(int, log.stem.removeprefix("portal-").rsplit("-", 2))
    assert 0 < radius < 256
    rows = {}
    variants = Counter()
    lines = log.read_text().splitlines()
    for line in lines:
        if not line.startswith("LOOT "):
            continue
        _, seed, _, _, variant, _, slots = line.split()
        counts = Counter()
        for slot in slots.split(";"):
            if slot != "_":
                item, n = slot.split(":")
                counts[item] += int(n)
        assert not counts.keys() - set(ITEMS)
        variants[variant] += 1
        rows[int(seed) % (1 << 64)] = counts
    assert rows and any(s.startswith("DONE ") and int(s.split()[2]) == len(rows) for s in lines)
    nether = "ruined_portal_nether" in variants
    source = "ruined_portal_nether" if nether else "ruined_portal"
    spec = query([dict(id="p", structure=source, mode="mixed",
                       dimension="nether" if nether else "overworld",
                       within=dict(anchor="origin", radius=radius))])
    predicates = [{item: 1} for item in ITEMS]
    predicates.extend([{"obsidian": 4}, {"gold_ingot": 4, "lodestone": 2},
                       {"iron_nugget": 14, "flint_and_steel": 1},
                       {"golden_apple": 1, "gold_nugget": 9}, {"obsidian": 100}])
    for i, required in enumerate(predicates):
        spec["loot_filters"] = [dict(constraint="p", structure="auto", required=required)]
        expected = sorted(seed for seed, row in rows.items() if all(row[k] >= n for k,n in required.items()))
        _, actual = run(scanner, spec, first, count, tmp / f"{log.stem}-{i}.txt")
        actual = sorted(seed % (1 << 64) for seed in actual)
        if expected != actual:
            raise AssertionError((log.name, required, len(expected), len(actual), sorted(set(actual)^set(expected))[:12]))
    print(log.name, len(rows), "chests matched", len(predicates), "queries", variants, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, required=True)
    parser.add_argument("logs", nargs="+", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        for path in args.logs:
            scan_portals(args.scanner.resolve(), Path(work), path)
