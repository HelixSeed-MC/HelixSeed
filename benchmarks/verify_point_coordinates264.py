"""Verify every projected coordinate and both terrain-cover modes.

Run after verify_point_oracle264.py --generate and verify_first_pieces264.py --generate.
Pass --build for the first run. The GPU library comes from --resources.
"""

import argparse
import os
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_placement import SETS
from verify_first_pieces264 import HORIZONTAL
from verify_points264 import FIRST, ROOT


def batches(paths):
    villages = ["village_" + s for s in ("plains", "desert", "savanna", "snowy", "taiga")]
    portals = ["ruined_portal" + s for s in ("", "_desert", "_jungle", "_swamp", "_mountain", "_ocean")]
    groups = defaultdict(list)
    for path in paths:
        done = False
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("POINT "):
                _, seed, cx, cz, key, x, y, z, cover = line.split()
                if key == "ruined_portal_nether":
                    name, variant = key, 0
                else:
                    name = "villages" if key in villages else "ruined_portals"
                    variant = (villages if name == "villages" else portals).index(key) + 1
            elif line.startswith("CENTER "):
                _, name, seed, cx, cz, x, y, z, cover = line.split()
                variant = 0
            else:
                if line.startswith("DONE "):
                    done = True
                continue
            groups[name].append((int(seed) % (1 << 64), int(cx) * 16, int(cz) * 16, variant, x, y, z, cover))
        if not done:
            raise RuntimeError(f"Incomplete oracle file {path}")
    for name, points in groups.items():
        xyz = name not in HORIZONTAL and name != "ruined_portal_nether"
        terrain = xyz and name != "bastion_remnant"
        yield f"{SETS.get(name, name)} {len(points)} {int(xyz)} {int(terrain)}\n"
        for point in points:
            yield " ".join(map(str, point)) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resources", type=Path, default=ROOT)
    parser.add_argument("--dir", type=Path, default=Path(tempfile.gettempdir()) / "helix-points")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("logs", nargs="*", type=Path)
    args = parser.parse_args()
    base = args.dir.resolve()
    source = base / f"oracle-{FIRST}-100000-96-80"
    logs = args.logs or [
        source / "villages.log",
        source / "ruined_portals.log",
        base / f"first-pieces-{FIRST}/pieces.log",
    ]
    exe = base / "point_probe264.exe"
    if args.build:
        subprocess.run(
            [
                "zig",
                "c++",
                "-std=c++20",
                "-O2",
                "-DNDEBUG",
                "benchmarks/point_probe264.cpp",
                "native/libscanner_core.dll.a",
                "-o",
                str(exe),
            ],
            cwd=ROOT,
            check=True,
        )
    env = os.environ.copy()
    env["PATH"] = str(args.resources.resolve() / "native") + os.pathsep + env["PATH"]
    subprocess.run(
        [exe, args.resources.resolve()], input="".join(batches(logs)), text=True, env=env, check=True
    )
