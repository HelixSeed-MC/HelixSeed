# Faster structure coordinates in 26.4 Mixed scans

A trial chamber's first corridor has a fixed footprint and a seed-dependent rotation and height. Both possible start templates measure 19 × 20 × 19 blocks. Once the scanner has confirmed the start, it can recover the center from the generator's random draws. That removes world creation and decoration from this height check. It leaves the placement, biome and strict start tests in place.

## Try two searches

Enable **Advanced mode** and use Minecraft 26.4 in **Mixed** mode. Both examples start at seed `51564531114733` and use the origin as the search anchor.

1. For the [chamber height search](trial.query.json), choose **trial_chambers**, enter radius **64**, and add **Y range** with origin as the reference. Set min to **-25** and max to **-20**. The first 4,000 seeds give [35 results](trial.txt). Middle-click `51564531114735` to see the first corridor center at **57, -23, 23**.
2. For the [village and chamber search](trial_pair.query.json), choose **village** within **96** blocks and **trial_chambers** within **64**. Under trial chambers add **Horizontal distance**, select the village as the reference and enter **48** for max. The first 400,000 seeds give [89 pairs with coordinates](trial_pair.tsv), sorted by horizontal distance. On seed `51564531408649` the town center is at **43, 69, 27** and the first corridor center is at **41, -27, 25**.

The radii select structure starts. Position rules compare the same points shown on middle-click. Each structure must satisfy all of its rules at one start, including when several possible starts lie in the radius.

## Performance

Tests ran on Windows with an Intel Core i5-13400F, an NVIDIA GeForce RTX 5060 Ti (16 GB, driver 610.88) and the installed PrismLauncher 26.4 client. [Build hashes](builds.json) identify the previous `26.4-cover` and new `26.4-points` packages.

The clock starts before launching each native scanner process and stops after exit, including a complete text export. It excludes Electron startup, post-run file comparisons, and the separate Minecraft verification. The tests use warm installations with fresh scanner processes. The first scanner invocation after rebuilding took 0.99 seconds for a 20,000-seed village warm-up on the final package. An earlier development build took 7.53 seconds on its first launch. These warm-ups are excluded from the tables.

Exact mixed mode used balanced batches, multi placement, full seed output (`lift64`), no candidate cap and no surrogate. The harness checked full physical input counts, lossless status and zero skips, drops and cap prunes. It compared sorted seed lists including duplicates. The [paired measurements](paired.json) include queries, all times, placement counts and SHA-256 digests of the sorted seed IDs. Speedups divide the previous median elapsed time by the new median. Runs alternated which build went first when repeated.

| Search (blocks) | Inputs | Matches | Previous time | New time | Previous seeds/s | New seeds/s | Speedup |
|---|---:|---:|---:|---:|---:|---:|---:|
| Chamber Y -25 to -20, radius 64 | 4,000 | 35 | 122.2144 s | 0.1762 s | 33 | 22,701 | 693.588× |
| Village and chamber, horizontal gap up to 48 | 400,000 | 89 | 179.5174 s | 0.1777 s | 2,228 | 2,251,357 | 1,010.392× |
| Village Y 70, radius 96 | 500,000 | 287 | 15.5660 s | 0.2485 s | 32,121 | 2,012,054 | 62.639× |
| Portal in a natural cave, radius 80 | 150,000 | 127 | 15.7357 s | 0.3580 s | 9,532 | 418,936 | 43.949× |
| Portal X -16 to 16, radius 80 | 300,000 | 3,194 | 26.7158 s | 0.2229 s | 11,229 | 1,346,083 | 119.872× |
| Village within 96 and portal within 80 | 100,000,000 | 51,712 | 0.9659 s | 0.9442 s | 103,525,134 | 105,905,458 | 1.023× |
| Village within 96 | 20,000,000 | 248,747 | 0.7478 s | 0.7486 s | 26,745,098 | 26,717,847 | 0.999× |
| Portal within 80 | 10,000,000 | 413,580 | 1.2933 s | 1.2779 s | 7,732,040 | 7,825,512 | 1.012× |

The first five searches use position filters. The last three are ordinary controls. Their small timing differences give no evidence of a large general improvement to placement or ordinary mixed scans.

The [larger runs](throughput.json) below measure only the new build. Each row uses the median of three launches and full exports. These show sustained processing rates on larger inputs. The independent comparison with Minecraft covers the smaller reference ranges.

| Search (blocks) | Inputs | Matches | New time | New seeds/s |
|---|---:|---:|---:|---:|
| Chamber Y -25 to -20, radius 64 | 10,000,000 | 96,133 | 0.3130 s | 31,949,923 |
| Chamber Y -25 to -20, radius 64 | 100,000,000 | 961,128 | 0.9257 s | 108,023,336 |
| Chamber in a natural cave, radius 64 | 10,000,000 | 30,334 | 3.3862 s | 2,953,133 |
| Village and chamber, horizontal gap up to 48 | 100,000,000 | 21,482 | 0.8022 s | 124,663,937 |
| Village and chamber, horizontal gap up to 48 | 1,000,000,000 | 215,362 | 1.7281 s | 578,681,836 |
| Village and chamber, horizontal gap up to 48 | 10,000,000,000 | 2,151,806 | 11.0823 s | 902,342,584 |

All three 10-billion-seed exports agreed. Every returned seed was unique and inside the requested range. Restricting the results to the first 400,000, 100 million or 1 billion seeds reproduced each smaller export. Four [separately scanned windows](windows.json) also agreed, including windows across offsets 2^31, 2^32 and 2^33 and the final 400,000 seeds. These are consistency checks within HelixSeed. The vanilla comparison for this pair covers the first 400,000 seeds.

## Accuracy and scope

An audit against the installed 26.4 client checked all 180 camp tent footprints and center heights, 32 town center entries, 13 portal shapes and chest offsets, and 15 other start templates. The [independent checks](vanilla.json) use Minecraft's own placement and structure generation over contiguous seed ranges. All 120 exported ID lists matched, including negative seeds, negative coordinates, both terrain choices and combined village and portal rules. For the 400,000-seed pair search the client found 736 placement pairs, 160 generated pairs and 89 matches within 48 horizontal blocks.

The packaged desktop app exported the same 35 and 89 IDs as the two examples. Middle-click reported both structures' coordinates for a matched pair. A further [16 comparisons against the previous version](regression.json) covered linked anchors, level tolerances, overlapping search areas, village buildings and styles, abandoned villages and loot. Their full result lists matched across 7,768,000 inputs.

A separate probe read Minecraft's template bounds and transformed chest coordinates from the reference logs. It used the recorded winning variant to isolate the geometry from start selection, which the full searches test separately. The probe checked 9,142 X/Z points. Of these, 8,486 also had exact Y checks and 8,407 had surface and cave checks. A snowy taiga camp on seed `51564531119977` exposed a one-block error during development. The final code accounts for nine taller tent templates and passes the Y 115 rejection and Y 116 acceptance checks. No mismatches remained in these samples. These tests do not establish equivalence over every possible seed.

| Structure | Coordinates calculated after strict validation |
|---|---|
| Village | Town center. The first free surface block determines Y. |
| Overworld ruined portal | Transformed chest. CUDA samples the winning template's center and corners for Y, plus the chest column for cover. |
| Trial chambers, ancient city, ocean monument | First-piece center from template and placement geometry. CUDA samples the base column for cover. |
| Trail ruin, abandoned camp, pillager outpost | First-piece center after surface projection. The generator and the bounding box use different midpoint rounding rules. |
| Bastion remnant | First-piece center. Nether terrain cover uses the original worker. |
| Nether ruined portal, fortress, desert pyramid, jungle temple, swamp hut | Horizontal position only. The original worker handles Y and cover. |

The scanner still uses the original worker for unsupported points, unresolved winners and unavailable GPU operations. A loot or structure check can independently require the game. Terrain classification samples the undecorated base column. A solid roof and air at the target or one block above count as cave. A buried point qualifies for neither surface nor cave. Set `HELIXSEED_DISABLE_POINTS=1` for diagnostic comparisons with the original point lookup. Minecraft 26.3 retains its existing validation path. Forcing worker point lookup on five 26.4 searches preserved all seed IDs. The final package also passed the 26.3 cover and linked height checks and a 26.4 desktop map preview test.

## Reproduce the checks

Run these commands from the repository root with Windows, the matching PrismLauncher installation, JDK 25, Python, Zig and the two packaged builds. The template audit uses the `nbtlib` Python package. Regenerating the vanilla references and timing the previous build can take several minutes per query. Omit `--generate` to reuse local reference logs under `%TEMP%\helix-points`.

```powershell
$resources = "dist-ts/26.4-points/HelixSeed-win32-x64/resources"
$exe = "$resources/native/scanner_native.exe"
$old = "dist-ts/26.4-cover/HelixSeed-win32-x64/resources/native/scanner_native.exe"
$base = "$env:TEMP/helix-points"
$measure = @("--scanner", $exe, "--old", $old, "--runs", "3", "--dir", "$base/release")
python benchmarks/verify_points264.py --scanner $exe --old $old --count 20000 village
python benchmarks/verify_points264.py @measure --count 4000 trial
python benchmarks/verify_points264.py @measure --count 400000 trial_pair
python benchmarks/verify_points264.py @measure --count 500000 vheight
python benchmarks/verify_points264.py @measure --count 150000 cave
python benchmarks/verify_points264.py @measure --count 300000 xrange
python benchmarks/verify_points264.py @measure starter village portal
python benchmarks/verify_points264.py @measure --mode new --count 10000000 trial trial_cave
python benchmarks/verify_points264.py @measure --mode new --count 100000000 trial_pair trial
python benchmarks/verify_points264.py @measure --mode new --count 1000000000 trial_pair
python benchmarks/verify_points264.py @measure --mode new --count 10000000000 trial_pair
python benchmarks/verify_points264.py --scanner $exe --old $old vheight pheight surface cave match route xrange equal linked abandoned pair style smith loot negative both
```

The following checks generate their own reference positions. They require no previous HelixSeed build.

```powershell
python benchmarks/verify_point_templates264.py
python benchmarks/verify_point_oracle264.py --generate --scanner $exe
python benchmarks/verify_point_oracle264.py --generate --scanner $exe --nether --count 10000 --first -987654321008479
python benchmarks/verify_first_pieces264.py --generate --scanner $exe
python benchmarks/verify_first_pieces264.py --generate --scanner $exe --extra --first -987654321008479
python benchmarks/verify_trial_pair264.py --generate --scanner $exe
python benchmarks/verify_point_coordinates264.py --build --resources $resources
python benchmarks/verify_point_coordinates264.py --resources $resources "$base/first-pieces--987654321008479/extra.log" "$base/oracle--987654321008479-10000-96-80/ruined_portals-nether.log"
python benchmarks/verify_advanced.py $exe
python benchmarks/verify_cover.py $exe
python benchmarks/verify_heights.py $exe
```
