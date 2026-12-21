# Minecraft 26.x world generation checks

The reference runs used the five installed PrismLauncher clients and default world settings. Minecraft selected candidate chunks across the Overworld, Nether and End. The oracle requested STRUCTURE_STARTS and checked for actual start pieces. HelixSeed ran a one-seed exact mixed search at each vanilla locate position with a radius of one block.

| Version | Selectors with hits | Locations | Checks | Vanilla positives | Misses | Extras | Scanner seconds | Of which strongholds |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 26.1.1 | 23 | 4,016 | 4,088 | 737 | 0 | 0 | 72.61 | 68.31 |
| 26.1.2 | 23 | 4,016 | 4,088 | 737 | 0 | 0 | 101.62 | 98.53 |
| 26.2 | 23 | 4,016 | 4,088 | 737 | 0 | 0 | 66.51 | 60.65 |
| 26.3 | 24 | 4,053 | 4,125 | 750 | 0 | 0 | 68.68 | 65.94 |
| 26.4 | 24 | 4,053 | 4,125 | 750 | 0 | 0 | 2.90 | 0.45 |

[Individual selector results](profile-structures.csv) include world seeds as signed 64-bit integers. Import the seed column as text to preserve every digit.

## Coverage and timing

- Worlds 0, -987654321012345 and 726359199232181325. Each random-spread set samples up to 768 placements per world, stopping after at least 12 attempts and three starts. Every world includes all 128 stronghold positions. Abandoned camps appear from 26.3. Each Nether complex location tests the combined selector and both specific structures, so successful checks can count a start twice.
- Time sums desktop scan requests through completion, including lazy worker startup. The individual queries have substantial overhead and ran alongside reference generation. These timings describe this test workload. Bulk search speed varies by query.
- On seed zero the previous builds missed five strongholds per version on 26.1.1, 26.1.2 and 26.2, and four on 26.3. Older climate boxes can overlap. After geometric filtering, the matching vanilla Java worker now resolves uncertain relocations for those versions. This adds startup cost and needs the matching client. 26.4 keeps GPU relocation.
- GPU WORLD_SURFACE_WG height comparisons matched 2,048 random Overworld columns per version on seed zero. A Java terrain spot check matched the first 256 per version. The 26.1 patch routers compared equal. 26.2 has a separate density graph.
- The packaged scanner matched saved vanilla results on 100,000 seeds per version for village plus ruined portal within 64 blocks of origin, with 10 hits each. Individual village, portal and desert pyramid searches within 256 blocks also matched on 512 seeds per version and 2,048 for 26.2. The same seeds matched spawn chunks and two biome samples each.
- This test covers every available structure selector. It samples placements and does not exhaust seeds, variants, custom settings, loot or individual blocks.

## Repeat the all-structure and GPU height tests

From the repository root with Java 25, local Prism clients, Python, NumPy and CUDA available, run

```powershell
python benchmarks/verify_all_profiles.py --resources dist-ts/profile-terrain/HelixSeed-win32-x64/resources --logs "$env:TEMP/HelixSeed-profile-check"
```

Add `--reuse` to replay the same completed vanilla logs. The test writes per-world JSON, stderr logs and structures.csv to the log directory.
