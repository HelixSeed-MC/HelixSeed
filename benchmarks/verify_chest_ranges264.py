"""Verify complete mixed scans, including starts and actual decorated containers.

Use a 26.4 Prism installation and Java 25. The reference enumerates starts
with the game first and inspects every matching loot table in those chunks.
These structures have at most one start of that type in those chunks.
"""
import argparse
from collections import Counter
import os
from pathlib import Path
import subprocess
import tempfile

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import runtime, ROOT, WORKER
from verify_buildings264 import FIRST, run
from verify_boost264 import with_loot
from verify_direct264 import constraint
from verify_normal264 import ready, desktop

CASES = {
    "desert_pyramid": (300_000, {"diamond": 1}),
    "buried_treasure": (10_000, {"diamond": 1}),
    "shipwreck": (15_000, {"diamond": 1}),
}


def java(work, cp, main, args, stdin=None):
    work.mkdir(exist_ok=True)
    (work / "server.properties").touch()
    result = subprocess.run(["java", "-Xmx2g", "-XX:ActiveProcessorCount=4", "-cp", cp, main, *args],
                            cwd=work, input=stdin, text=True, capture_output=True, timeout=1200)
    if result.returncode:
        raise RuntimeError(result.stderr[-2000:] + result.stdout[-500:])
    return result.stdout.splitlines()


def reference(work, cp, name, count, req):
    lines = java(work / (name+"-range"), cp, "RangeOracle264", [name+"s", str(FIRST), str(count), "16"])
    positions = [s.split()[1:4] for s in lines if s.startswith("CASE ") and not s.endswith(" -")]
    summary, = [s for s in lines if s.startswith("DONE ")]
    assert int(summary.split()[2]) == len(positions) > 0
    print(name, summary, flush=True)
    payload = "".join(f"{seed}\t{name}\t{int(x)*16}\t{int(z)*16}\n" for seed,x,z in positions)
    output = java(work / (name+"-chests"), cp, "VanillaChest264", [], payload)
    chests = [line.split("\t")[2] for line in output if line.startswith("HELIX\t")]
    assert len(chests) == len(positions)
    totals = {}
    for (seed,x,z), result in zip(positions,chests):
        items = Counter()
        for row in result.split("|"):
            if not row:
                continue
            for item in row.split("@")[2].split(";"):
                if item != "_":
                    key, n = item.split(":")
                    items[key] += int(n)
        totals.setdefault(int(seed), []).append(items)
    hits = matching(totals, req)
    print(name, "reference", sorted(hits), flush=True)
    return totals


def matching(totals, req):
    return sorted(seed for seed, groups in totals.items()
                  if any(all(items[k] >= n for k,n in req.items()) for items in groups))


def verify(work, scanner, cases, use_desktop=False):
    cp = os.pathsep.join([str(work), runtime()])
    source = (WORKER/"src/main/resources/VanillaChest264.java").read_text()
    # Omit the scanner's piece ownership predicate from the oracle. Inspect
    # every chest of this type in the selected chunks, even below the piece.
    a = source.index('                    if (source.equals("desert_pyramid"))')
    b = source.index("                    if (chest.getLootTableSeed()", a)
    source = source[:a]+source[b:]
    # Use the normal unbounded biome source and all piece chunks. Generate
    # FEATURES in a fixed order before promoting to FULL and unpacking the
    # real containers. First-piece height adjustment can depend on which
    # chunk wins a parallel decoration race (especially beached shipwrecks).
    for before, after in [
        ("current.chestOrigin = origin;", "current.chestOrigin = null;"),
        ("current.inspect(fields[1], x, z, false)", "current.inspect(fields[1], x, z, true)"),
        ("if (!open) {\n                // Adjacent", "{\n                // Adjacent"),
    ]:
        assert source.count(before) == 1
        source = source.replace(before, after)
    (work/"VanillaChest264.java").write_text(source)
    subprocess.run(["javac", "-proc:none", "-cp", cp, "-d", work, work/"VanillaChest264.java",
                    ROOT/"benchmarks/RangeOracle264.java"], cwd=work, check=True)
    references = {name: reference(work, cp, name, *CASES[name]) for name in cases}
    worker = ready(scanner)[0] if use_desktop else None
    try:
        for multiplier in ((1, 2) if use_desktop else (1,)):
            for name in cases:
                count, req = CASES[name]
                req = {key: n * multiplier for key, n in req.items()}
                expected = matching(references[name], req)
                spec = with_loot([constraint("p",name,16)], "p", req)
                if worker:
                    stats, hits = desktop(scanner, spec, FIRST, count, work, name+str(multiplier), worker)
                    elapsed = stats["seconds"]
                else:
                    elapsed, hits = run(scanner, spec, FIRST, count, work/(name+".txt"))
                assert hits == expected, (name,hits,expected)
                print(name, req, len(hits), "matched vanilla", f"{elapsed:.3f}s", flush=True)
    finally:
        if worker:
            worker.stdin.close()
            worker.wait(timeout=45)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, required=True)
    parser.add_argument("--desktop", action="store_true", help="reuse the worker and change the thresholds")
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp), args.scanner.resolve(), args.cases, args.desktop)
