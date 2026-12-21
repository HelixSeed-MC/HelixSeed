# HelixSeed 26.4 performance and accuracy

Both builds ran on the same Windows machine with an Intel Core i5-13400F, an NVIDIA GeForce RTX 5060 Ti (16 GB, driver 610.88) and the local PrismLauncher 26.4 client. The reference is the previous `26.4-loot` package. The candidate is the `26.4-hour` package.

## Reproduce the two-location searches

In Builder, select 26.4 and Mixed. The [same chunk](two_chunks.query.json) and [within 16 blocks](two_nearby.query.json) searches require a village within 464 blocks of each of two points, (0, 0) and (2048, 2048). Each village must have a ruined portal within the specified distance of its start. The starts are on a 16-block grid, so a one-block radius selects the same chunk. These are start coordinates. The structures' visible blocks can extend into other chunks.

Each scan covers 500,000,000 input seeds starting at 51,564,531,114,733 and displays 20 results at most. Use file export to keep all results. Both queries were also run through the packaged UI with file export.

## Timings

Rates count input seeds per second from native scanner launch through exit, including writing every result. Each 500M or smaller test ran three times per build, alternating which build went first. The table uses the median of each build's elapsed times. Electron UI startup and the separate vanilla reference generation are outside these times. We launched the executables and loaded the GPU module during verification before collecting the timings. First use after a rebuild can take longer. The timings are specific to these queries and this machine.

Exact mixed mode used balanced batches, multi placement, no candidate cap, no surrogate and `lift64` file output. The harness compared sorted IDs, checked their multiplicities and checked the lossless counters for each run. [Linked timings and queries](linked.json) and [ordinary timings and queries](common.json) include all the measured times, candidate counts and hashes. The placement export measurement uses [its own test](export.json).

| Query (blocks) | Inputs | Matches | Previous seeds/s | New seeds/s | Speedup |
|---|---:|---:|---:|---:|---:|
| Two locations, same-chunk portals | 500,000,000 | 66 | 9,112,126 | 2,225,141,608 | 244.20× |
| Two locations, portals within 16 | 500,000,000 | 1,570 | 8,172,234 | 1,868,952,770 | 228.70× |
| Two locations, same-chunk portals | 1,000,000,000 | 141 | 9,245,260 | 3,897,842,233 | 421.60× |
| Village within 64 | 50,000,000 | 302,562 | 23,377,233 | 27,525,975 | 1.18× |
| Ruined portal within 64 | 10,000,000 | 270,378 | 8,713,684 | 9,993,989 | 1.15× |
| Village and portal, both within 64 | 500,000,000 | 81,995 | 493,109,242 | 696,405,988 | 1.41× |
| Starter preset, village within 96 and portal within 80 | 100,000,000 | 51,712 | 63,086,667 | 71,316,767 | 1.13× |
| Both within 64, portal with 10 obsidian and flint and steel | 500,000,000 | 1 | 744,218,944 | 1,632,774,086 | 2.19× |
| Abandoned village within 64 | 200,000,000 | 23,939 | 320,029,033 | 470,513,839 | 1.47× |
| Village within 64, portal within 80 of that village | 50,000,000 | 20,465 | 123,081,559 | 159,287,310 | 1.29× |
| Village within 464, portal within 16 of that village | 50,000,000 | 155,548 | 32,945,406 | 41,376,315 | 1.26× |
| Village within 464, same-chunk portal | 50,000,000 | 31,492 | 94,621,541 | 117,011,644 | 1.24× |
| Abandoned village within 464, same-chunk portal | 200,000,000 | 2,467 | 519,147,995 | 822,042,241 | 1.58× |
| Portal within 128 with at least 5 obsidian | 20,000,000 | 18,672 | 11,076,261 | 27,888,577 | 2.52× |
| Village within 64 with a toolsmith or weaponsmith | 200,000 | 557 | 81,388 | 203,280 | 2.50× |
| Same building filter, abandoned only | 1,000,000 | 56 | 2,111,064 | 4,150,413 | 1.97× |
| Placement only, village within 320, export all IDs | 4,500,000 | 3,274,009 | 9,328,873 | 13,432,563 | 1.44× |

The two-location comparisons went from 54.872 s to 0.225 s for the same chunk and from 61.183 s to 0.268 s within 16 blocks. The previous GPU pass sent 491,600,319 candidates to later stages. The new pass sent 1,176 and 28,741, respectively. Both builds inspected every input seed. The large improvement depends on requiring several linked conditions that are unlikely to hold together. Ordinary single-structure queries have less work to eliminate.

## Vanilla verification of the full 500M range

The [independent oracle](../TwoLocationOracle264.java) used the installed 26.4 registry to compute potential chunks at both locations for every seed. For the 28,741 seeds with a placement pair at each location within 16 blocks, it used the game's structure generation and biome checks. All placement IDs and both mixed lists matched. The [vanilla comparison](vanilla.json) records the counts and hashes. The UI exports also matched those hashes after sorting. The [66 same-chunk seeds](two_chunks-seeds.txt) are a subset of the [1,570 nearby seeds](two_nearby-seeds.txt).

Run the same-chunk example from the repository root. For the nearby search, use `two_nearby.query.json` instead.

```powershell
native\scanner_native.exe --query-file benchmarks/26.4-hour/two_chunks.query.json --mc-version 26.4 --scan-mode mixed --compiled-stage-a-mode multi --start 51564531114733 --count 500000000 --max-print 20 --output-mode lift64
```

## Scaling the same-chunk query

The one-billion-seed run of the same-chunk search doubles only the range length. The [raw timings](billion.json) include every run. The median went from 108.164 s to 0.257 s (421.60× over 3 runs per build). Both builds returned the same 141 IDs. The first 500 million seeds are covered by the independent enumeration above. Extending the range amortizes startup and GPU initialization across more input seeds.

For the second 500 million seeds, we [replayed](replay.json) all 1,221 same-chunk placement candidates through vanilla generation. Its final 75 matches agreed exactly. This replay checks the candidates the scanner reported. It cannot detect missing placements outside the independently enumerated range.

The [141 seed IDs](billion-seeds.txt) were exported through the packaged UI and matched the full benchmark digest.

## How the scanner saves work

* CUDA now checks chains, siblings and independent groups before transferring candidates. A match for one child must agree with the other children on the same parent. The small graph path can track eight constraints and 64 candidate regions. Disjoint pairs use a separate path. Wider mixed queries can use one selective pair as a necessary condition, then replay all rules.
* A nearby buried treasure check visits only the possible chest offsets around the actual parent. The exact frequency check includes vanilla's nine-block locate offset. Larger disks can use the native chunk index.
* The terrain code shares identical grid vertices between village pieces, evaluates the height proof in parallel and retains full projection for unresolved columns. A fast shuffle replays the original random stream whenever a rejection is possible. Ruined portals can skip variants that cannot win or supply the required loot.
* The scanner tries inexpensive loot and abandoned checks before village layout work. Buried treasure, desert pyramid and shipwreck predictions only rule out impossible rolls. The vanilla worker still checks surviving physical containers. Seed export formats a block of IDs at a time.

## Additional checks

* All 20 linked placement fixtures passed in synchronous and asynchronous mode, including negative coordinates, a low-48 wrap, rejected Java draws, triangular spread, treasure frequency, multiple roots and shared parents. Five linked mixed fixtures agreed with vanilla. The default 1M-seed village placement check counted 25,176 results with Lightspeed on and off, with and without file export.
* The GPU and CPU village paths agreed on 18,082 hits among 75,427 candidates over 3M seeds. All 22 vanilla climate boundary fixtures passed. In four vanilla ranges, all 238,431 village pieces from 1,909 villages matched in order. The abandoned village with a toolsmith or weaponsmith returned the same 56 seeds over 1M inputs.
* Five fresh 100,000-seed ruined portal ranges matched vanilla, including the Nether and a negative seed range. All 9,128 Overworld placement candidates were resolved on the GPU. The portal loot tests matched 31 item predicates on each of three vanilla ranges covering 6,440 chests in total.
* Independent loot checks matched 20,000 buried treasure chest rolls, 80,000 pyramid rolls, 40,000 shipwreck layouts and 28,549 shipwreck treasure rolls. For physical diamond searches within 16 blocks, the 300,000-seed pyramid, 10,000-seed buried treasure and 15,000-seed wreck ranges yielded five, four and three IDs, respectively. All matched vanilla.
* **Accuracy correction.** The previous generic bounding-box check missed desert pyramid chests 11 blocks below the base. For example, seed `51564531137188` has three diamonds at (10, 57, 24). The scanner now checks the four actual chamber positions and the loot table. This intentional change is excluded from old-versus-new speed ratios.
* Raw, signed 64-bit and combined text exports matched the previous writer on positive, negative and boundary ranges in both placement and mixed modes. Passing these finite comparisons cannot guarantee every possible seed or filter combination.

## Commands

Run from the repository root in PowerShell with Java 25, Python, the local PrismLauncher 26.4 libraries and the two Windows packages. The vanilla oracle starts independent instances for its partitions. Reduce `--jobs` on a memory-constrained machine.

```powershell
$old = "dist-ts/26.4-loot/HelixSeed-win32-x64/resources/native/scanner_native.exe"
$new = "dist-ts/26.4-hour/HelixSeed-win32-x64/resources/native/scanner_native.exe"
python benchmarks/verify_two_locations264.py --scanner $new --jobs 5
python benchmarks/verify_boost264.py --baseline $old --scanner $new --cases two_chunks two_nearby --repeats 3
python benchmarks/verify_boost264.py --baseline $old --scanner $new --cases village portal both starter starter_loot abandoned nearby linked same_chunk linked_abandoned obsidian smith zombie_smith --repeats 3
python benchmarks/verify_boost264.py --baseline $old --scanner $new --cases two_chunks --count 1000000000 --repeats 3
python benchmarks/verify_same_chunk_replay264.py --scanner $new --jobs 3
python benchmarks/verify_seed_export.py --scanner $new --baseline $old --dense 4500000 --repeats 3
python benchmarks/verify_linked_placement264.py --scanner $new
python benchmarks/verify_chest_ranges264.py --scanner $new
```

## Rebuilding the changed Windows components

This package targets the local CPU with Zig's `-march=native`. For another machine, build on that machine or select an appropriate CPU target. The CUDA library includes native code for this GPU and a PTX fallback. Other GPUs were not tested.

These commands assume the standard core DLL and import library, CUDA placement DLL, Java worker and runtime dependencies have already been built. Run them after any Maven clean build and before staging the Electron app. Set `JAVA_HOME` to a JDK 25 installation and `CUDA_PATH` to CUDA 13.

```powershell
zig c++ -std=c++20 -O3 -march=native -DNDEBUG native/scanner_native.cpp native/libscanner_core.dll.a -o native/scanner_native.exe
python cuda/build_village_climate.py
$worker = "GPULootSeedFinder/target"
Copy-Item GPULootSeedFinder/src/main/resources/VanillaChest264.java "$worker/classes/VanillaChest264.java" -Force
& "$env:JAVA_HOME/bin/jar.exe" uf "$worker/GPULootSeedFinder-1.0-SNAPSHOT.jar" -C "$worker/classes" VanillaChest264.java -C "$worker/classes" cuda/village264.dll
```

[Package component hashes](builds.json) identify the exact scanner and validation binaries.
