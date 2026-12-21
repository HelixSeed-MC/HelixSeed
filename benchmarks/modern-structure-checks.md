# Mixed structure checks for Minecraft 26.3 and 26.4

The Windows build was tested with the default Java Edition world generator, an RTX 5060 Ti and an Intel Core i5-13400F. The [build and test instructions](../README.md#minecraft-java-263-and-264) use the local game libraries.

## Comparison with vanilla

The range tests compared every saved seed with the game’s placement and generation results. All 50 ranges matched, with no missing or extra results. A seed tested against two different structure queries counts twice.

| Version | Suite | First seed | Ranges | Seed checks | Matching seeds |
| --- | --- | ---: | ---: | ---: | ---: |
| 26.4 | Default | 51564531114733 | 16 | 543,900 | 1,778 |
| 26.4 | Default | -987654321012345 | 16 | 543,900 | 1,821 |
| 26.4 | `--other` | 51564531114733 | 8 | 76,312 | 2,041 |
| 26.3 | `--standalone` | -987654321012345 | 10 | 217,912 | 1,341 |

[The range definitions](verify_mixed_starts264.py) include the count, radius and anchor for each structure. To repeat the negative 26.4 run, add `--first -987654321012345` to the default command. A separate 26.4 fallback run passed all 10 standalone cases with `HELIXSEED_DISABLE_DIRECT=1`.

[The chunk tests](verify_modern_starts.py) compared 1,307 candidate checks on 26.4 seed `0` and 1,371 on 26.3 seed `-987654321012345` against generated chunks. Each world included all 128 strongholds. A single query with all 24 structure choices succeeded on each version. The 26.4 shipwreck at (224, 128) matched trial chambers at (224, 80) at radius 48 and failed at 47.

## Buried treasure

Choose Mixed, use the origin and a radius of 16, and leave loot empty. The packaged app found both examples and copied the chest coordinates on middle-click followed by the copy button. A requirement of one Heart of the Sea passed and a requirement of two failed in each case.

| Version | Seed | Chest X Y Z |
| --- | ---: | --- |
| 26.4 | 51564531137199 | `9 63 9` |
| 26.3 | -987654321008479 | `9 57 9` |

With `HELIXSEED_TEST_VERSION` set to the desired version, run `python benchmarks/verify_modern_starts.py --dir "$env:TEMP/helix-check" --treasure native/scanner_native.exe` to repeat these checks.

## 26.4 buried treasure throughput

Each run started the packaged scanner at `51564531114733` with balanced batches, exact completeness, full 64-bit output, no loot and a single buried treasure rule at the origin. Wall time includes process startup and writing all matches to disk. The three runs at each radius returned identical seed lists with zero drops.

| Radius | Seeds per run | Matches | Run times in seconds | Median seeds/s |
| ---: | ---: | ---: | --- | ---: |
| 16 | 10,000,000 | 10,991 | 0.3695, 0.3562, 0.3548 | 28,077,647 |
| 96 | 1,000,000 | 27,812 | 0.6994, 0.7032, 0.7077 | 1,422,036 |

Larger radii include more candidate chunks. Checks that need the game runtime, such as stronghold relocation, some mineshaft layouts, End cities and physical loot, have additional startup and generation costs.
