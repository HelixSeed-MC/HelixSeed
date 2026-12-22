<p align="center">
  <img src="HelixSeed.png" width="220" alt="HelixSeed">
</p>

<h1 align="center">HelixSeed</h1>

<p align="center">
  Public beta · Windows x64 only · Minecraft Java Edition
</p>

HelixSeed searches Minecraft seeds for structures, biomes and loot. Use the desktop Builder to combine filters, then inspect matching seeds and structure coordinates.

## Install the public beta

1. Open [GitHub Releases](https://github.com/HelixSeed-MC/HelixSeed/releases/latest) and download only **`HelixSeed-<version>-Setup.exe`** under **Assets**.
2. Run Setup on **Windows 10 or 11 (x64)**. Keep the default folder (`%LOCALAPPDATA%\Programs\HelixSeed\app`) or choose a new or empty folder. Select any shortcuts you want.
3. Choose **Install** and approve any Windows prompts. Setup downloads the Windows app, verifies its SHA-256 checksum and installs missing dependencies. Select **View log** if a step fails.
4. Choose **Launch** to open HelixSeed. For checks that use Minecraft files, sign in to Prism Launcher and launch your chosen Minecraft version once.

The standard installation needs internet access and Windows' built-in `tar.exe`. The source ZIP is optional. Setup saves a verified copy of the Windows ZIP in `%LOCALAPPDATA%\Programs\HelixSeed\Packages` for offline use. If a ZIP beside Setup is outdated, Setup tries the saved copy or downloads a fresh one. You can run the app without Git, Node.js or the CUDA Toolkit. See the [installer guide](installer/README.md) for offline installation.

### Updates

Starting with Beta 3, HelixSeed checks GitHub for a newer public release at startup. Select the info button to read the release notes, **Later** to dismiss the notice, or **Update and restart** to download the Windows package. HelixSeed verifies its SHA-256 digest and waits for active scans to finish before restarting. Settings and saved searches stay in your profile. The previous installation remains in a sibling folder named `.helix-update-*/previous`.

If you use Beta 1 or Beta 2, install Beta 3 or later once with Setup in a new or empty folder to enable in-app updates.

### What Setup installs automatically

Setup checks for the **Microsoft Visual C++ x64 runtime**, **Java 25 JDK** and **Prism Launcher**. It installs missing components through WinGet, accepting the package and source agreements. If WinGet is unavailable, Setup downloads the installers directly from Microsoft and Prism Launcher and verifies their checksums.

- **GPU drivers** are managed separately. Install a compatible NVIDIA driver for CUDA. OpenCL supports a smaller set of searches.
- **Minecraft** is supplied through your own Prism installation. The beta supports Java Edition **26.1, 26.1.1, 26.1.2, 26.2, 26.3, 26.4 and 26.4.1**.

## Start a search

HelixSeed starts in **Smart Mode**, which combines Mixed validation with maximum throughput and exact completeness. In **Builder**, select your Minecraft version. Add a village near the origin, set the search radius and press **Run**. Middle-click a matching seed to inspect structure coordinates.

GPU predictions can differ from generated worlds. Verify important results in the selected Minecraft version. When reporting a mismatch in [GitHub Issues](https://github.com/HelixSeed-MC/HelixSeed/issues), include the seed, game version, query, scan mode, GPU backend and what you found in Minecraft.

---

## Features

- GPU-accelerated candidate prefilter (CUDA, multi-GPU aware)
- Strict CPU verification on survivors
- Builder with structure constraints, biome filters and loot filters
- One-click **Smart Mode** preset (mixed scan + maxed engine settings)
- Live telemetry: seeds-per-second, queue depth, GPU survivors, strict throughput, Java validation rejects
- In-app **User Guide**
- Ko-fi support button

---

## Architecture

HelixSeed has three layers:

```
Electron / TypeScript UI  →  native C++ scanner  →  CUDA prefilter
       (ui-ts/)                   (native/)              (cuda/)
```

### UI layer (`ui-ts/`)

The Electron app uses Vite and TypeScript. Builder configures searches and previews the scanner command. Results lists matching seeds, Telemetry charts scan performance and Documentation opens the user guide.

### Native scanner (`native/`)

C++ pipeline driven by `scanner_native.exe`. Implements three scan modes:

- **placement** — fast geometric placement test, may report false positives
- **strict** — runs stricter generation checks, using the selected game version where needed
- **mixed** — filters by placement first, then validates surviving candidates using GPU or CPU checks

### CUDA prefilter (`cuda/`)

`gpu_filter.dll` — multi-GPU aware kernel that throws away the obviously-failing majority of seeds before the CPU even looks at them.

### Vendored

- `cubiomes_26.1.2_fork/` — cubiomes retargeted to Minecraft 26.1.2
- `kaptainwutax/` — SeedFinding libraries (kept for future Java validation work)
- `GPULootSeedFinder/` — loot resolver and game-backed validation worker

---

## Minecraft Java 26.x world generation

26.1, 26.1.1 and 26.1.2 share the 26.1 CUDA profile. 26.2 and 26.3 each have their own. 26.4 and 26.4.1 share the 26.4 profile. Physical checks always use the selected Prism version. The early profiles use six-way climate trees, plains in the later dappled forest regions, and inclusive climate bounds. Sulfur caves start in 26.2, abandoned camps and dappled forests in 26.3, and ice caves in 26.4.

The 26.1 and 26.2 profiles use their own Overworld and Nether density functions, noise parameters and aquifer inputs. To regenerate them from PrismLauncher, run `python cuda/extract_early_terrain.py`. The extractor checks that both 26.1 patches agree and retains each profile's biome data. Rebuild the CUDA workers with `python cuda/build_village_climate.py` once with `HELIXSEED_PROFILE=1` and again with `HELIXSEED_PROFILE=2`. Copy the updated terrain resources into the Java build before packaging.

Stronghold settings use GPU ring relocation in Placement and Mixed. Strict runs the selected Minecraft version. Geometric checks still handle clear inclusions and exclusions. See the [five-version benchmark](benchmarks/profile-benchmark.md) for coverage and instructions.


Use **Mixed** to search for structures that actually generate in a vanilla world. Every default structure set is supported. Loot is optional. For example, choose `buried_treasure`, set a radius around the origin, and leave the loot table empty. Middle-click a result to see the chest coordinates when the chest is present.

- **Placement** checks candidate chunks for the 20 random-spread sets. Use `nether_complex` to search the shared fortress and bastion placements.
- **Mixed** checks the resulting start, including biome, terrain and variant eligibility. Use `fortress` or `bastion_remnant` to distinguish them. Strongholds use Minecraft's rings and preferred-biome search. A small radius at the origin cannot reach the first ring.
- Use the origin, a fixed block position or another constraint as the anchor. Distances use vanilla's locate position. Sibling rules must match the same parent. The inspector can show a different point inside the structure, such as a chest or the town center.
- A generated start does not guarantee a particular chest or inventory survives decoration. Add a supported loot filter to check contents. Use `lift64` output when copying a seed to Minecraft.

### Stronghold settings

Open the gear on a stronghold rule in Mixed mode. Select one or more exact counts. For example, choose 10/12, 11/12 and 12/12 to find portals needing at most two eyes. A separate library count applies to the same start. Empty groups impose no restriction.

The equivalent JSON field is `"structure_settings": {"eyes":["10","11","12"],"libraries":["2"]}`. Library checks read the stronghold pieces. For stronghold-only queries without spawn, loot, biome or advanced position filters, Placement predicts the eye count entirely on CUDA. It reconstructs the piece queue, evaluates terrain and carving, and rolls each frame in its own chunk. Mixed also uses CUDA for eyes and libraries. Both modes apply terrain density from all stronghold pieces before carving and account for overlapping trial chamber start corridors. Other decorations, including additional trial chamber rooms, can still change the count. Other constraints such as physical loot may still launch Minecraft. If the GPU cannot resolve a ring or layout, the scan reports an error. Use Strict to verify a result. Strict uses the selected game for relocation and counts actual portal frames. Combined queries use Mixed.

Run `python benchmarks/verify_stronghold_settings.py --mode placement --vanilla` to regenerate reference portals and test the scanner with Minecraft unavailable to its worker. Use `--mode mixed` to test with Minecraft disabled, or `--mode strict` for the vanilla path.

Run `python benchmarks/benchmark_stronghold_eyes.py` to time the same 32 seeds in Strict and Mixed and compare the saved seed lists. Run `python benchmarks/verify_gpu_portals.py` to compare individual GPU counts against generated vanilla frames.

### Physical loot checks in 26.x

With one desert pyramid, buried treasure or shipwreck rule, add the required items under **Loot filters** and select **GPU loot preview**. This runs a Mixed scan without launching Minecraft. It uses CUDA to project the terrain and reproduce the loot draws. Shipwreck previews cover treasure items only. Map, supply and weaponsmith chests still need normal validation. The CLI switch is `--gpu-loot-preview`. A CLI text export with that switch contains predictions.

Preview results are unverified. CUDA samples cave and canyon masks, frozen-ocean ice, beach depth and the terrain around nearby villages. The CPU assembles village pieces. The preview still omits some surface materials, template processors and later writes from other features. A chest can move or disappear. **Run** performs exact checks. Middle-clicking a preview requests a separate exact inspection and may start Minecraft. To compare the same range, set an explicit start seed.

Normal CUDA mixed scans save verified item counts locally in `%LOCALAPPDATA%\HelixSeed\cache\physical-<version>-v1.bin`. The file is limited to 8 MiB and contains world seeds, start chunks, sources and item totals. Entries can be replaced when different starts share a cache slot. Only physical inspections populate the file. The scanner can reuse them after a restart without loading the game. To clear this cache, close the app and delete that file. Set `HELIXSEED_DISABLE_CHEST_CACHE=1` to skip disk caching. Custom Prism root and game classpath overrides also bypass the disk cache.

The Windows CUDA desktop worker starts the vanilla helper on demand. It can reuse it across successful mixed scans until standby expires after two minutes of inactivity. The helper also keeps up to 4,096 inventories in memory. Stopping the scanner or closing the app clears this memory cache.

For pyramids, buried treasure, shipwrecks and weaponsmiths, the helper skips distant stronghold biome searches that cannot affect the chunks being generated. Chest checks still decorate neighboring chunks. Minecraft can adjust a multi-chunk piece when it first decorates it. Different chunk loading orders can change pyramid height or beached shipwreck loot. The scanner uses a fixed decoration order for repeatability.

For faster startup run `python GPULootSeedFinder/build_chests264.py` with JDK 25 and Prism 26.4 after Maven packaging and before staging the desktop app. The helper also runs directly from bundled Java source if the precompiled helper is absent or outdated.
- In supported 26.x versions, adding a biome filter selects Mixed mode and requires NVIDIA CUDA. Use `origin`, `spawn`, `fixed:x,z` or `constraint:id` (the start of the structure chunk). Radius 0 checks one block. A positive radius up to 8192 checks for any allowed biome inside the horizontal disk at the selected Y. Wider searches cost more. Separate filters must all pass. Use comma-separated biome names or `caves`.
- In supported 26.x versions choose `spawn` as a structure anchor or Overworld biome point in Mixed mode. CUDA searches both climate rings. If the result depends on the exact block, HelixSeed uses the matching Minecraft runtime to check the decorated terrain. These checks can dominate scan time. The anchor is the saved world spawn, before any randomized player offset.
- These checks target the default world generator. Custom data packs and terrain filters are outside the 26.3/26.4 scan. Desert wells and geodes are placed features.

### Advanced mode

Enable **Advanced mode** in Scan to show **Heights**, inline position rules, loot count editors and result measurements. Switching it off pauses all height and position rules, including distinct chunk checks. Visible structure rows and loot requirements still apply.

Use **Add position filter** under any structure. Combine inclusive distance ranges, signed X/Y/Z offsets, compass directions, alignment, local chunk coordinates and edge clearance. Choose the origin or a compatible structure as the reference. **Nether travel** scales Nether X/Z by eight and measures the gap in Overworld blocks. It does not simulate portal linking.

**Distinct copy** repeats a structure with its search area and structure settings, requiring a different start chunk from each prior row of its type in the dimension. The start chunk gap measures the larger of the X and Z chunk differences. Other position rules use middle-click coordinates after strict checks. The original search radii still apply.

### Structure heights

Open **Heights** next to **Add structure**. Enter an **Exact Y** or leave it blank for any height. To align structures, set **Level with** on each row to the same reference structure. A tolerance of 0 requires equal heights. With a reference at Y 71 and a tolerance of 6, Y 65 through 77 qualify. You can combine both rules.

Each row also has a **Terrain** choice. **Surface** requires no solid base terrain above the inspected point. **Cave** requires a solid roof plus air at the point or one block above. **Any** includes buried points too. The check ignores structure blocks and treats fluids as neither a roof nor air. It samples one column, so an open ravine can qualify as surface and a natural overhang can qualify as cave.

Applying a height rule selects Mixed mode. The check uses the same point as middle-click, such as a village town center or a treasure chest. A missing point cannot satisfy a height rule. Middle-click shows one combination that satisfies all the rules together. On Windows with CUDA, 26.4 Mixed scans calculate many of these points directly after strict validation. Horizontal distance filters can skip the height calculation. When a point depends on decoration or the scanner cannot resolve it exactly, it asks the original Java worker.

For example, to find trial chambers with the first corridor centered between Y -25 and -20, enable **Advanced mode**, choose **trial_chambers**, and add a **Y range** position filter relative to the origin. Enter -25 as the minimum and -20 as the maximum. Use **Exact Y** for a single height. See the [26.4 position benchmarks](benchmarks/26.4-points/README.md) for the measured speedups, supported structures and accuracy checks.

### 64 by 64 area preview

On Windows, middle-click a result and double-click a structure, or focus it and press Enter. The map shows 32 blocks west and north through 31 blocks east and south of the white ring. Hover to inspect coordinates. Escape goes back to the list. The map works independently of Advanced mode.

The native viewer samples 4,096 terrain columns and uses Cubiomes for biome colors. With CUDA, it replays village placement and samples the Overworld base surface. The CPU fallback estimates the surface and omits village layouts. Portal and shipwreck shapes are rotated locally. Buried treasure marks the chest. Some fixed-size structures get a bounding outline. Other results get a position marker. Placement candidates only show the start. Only the selected structure is projected. Colors, vegetation, post-processing, terrain adaptation and nearby structures are not a final block render.

An optional Y slice samples the HelixSeed density and aquifer libraries in Java 25. The preview does not start Minecraft. The existing seed inspector may still need the local game for strict checks or coordinates. The native sampler exits after 90 seconds of inactivity.

To rebuild the Windows viewer, run `python native/build_area_map.py` with nbtlib and the local Prism 26.4 installation. Build `zig c++ -std=c++20 -O3 -DNDEBUG native/area.cpp -o native/area.exe` and rebuild the loot worker classes before packaging. The generated area.map is a local material projection index. Run `python benchmarks/verify_area.py <resources-directory> <saved-layout-logs...>` with CUDA to check the projections against recorded village layouts.

### Full GPU searches on 26.x

Select **Mixed**, leave Stage A on **Auto**, and choose **Starter** to try it. In Results, open **Scan metrics** and look for **Full GPU** under Route. The CUDA scanner keeps candidates on the GPU between placement and generation. It sends back counts, the requested preview and all verified IDs when exporting.

The full CUDA path can check up to eight independent conditions at the origin or fixed coordinates. A search can span several placement regions. Each condition must require one generated start. The planner uses distinct placement rolls and a shared table of up to 16,384 regions. On a wide search, it keeps testing reachable starts until it confirms a match or exhausts the disk.

| Dimension | Structures eligible for Full GPU |
|---|---|
| Overworld | Abandoned camp, ancient city, buried treasure, desert pyramid, igloo, jungle temple, ocean monument, ocean ruin, pillager outpost, ruined portal, shipwreck, swamp hut, trail ruin, trial chambers, village, woodland mansion |
| Nether | Bastion remnant, fortress, Nether complex, Nether fossil, ruined portal |
| End | End city |

Mineshaft searches use GPU biome checks and compute the tunnel layout on the CPU when its height matters. Stronghold searches can use **Mixed / GPU rings** to check the preferred biomes around each nominal position. **Mixed / wide grid** handles placement grids that exceed the normal placement buffer. Links, settings, physical loot, height and position filters continue through mixed validation.

The scanner retries an overflowing GPU batch in smaller pieces. If the device cannot settle a check, mixed mode resumes from the first unconfirmed seed. Set `HELIXSEED_DISABLE_FULL_GPU=1` before starting HelixSeed to compare the two pipelines. Both use the same structure validators. Even at identical radii, structures with more placement attempts or more terrain checks can take longer. The Max preset skips placement tuning for CUDA mixed searches that share one device for both stages.

Run `python benchmarks/verify_full_scan264.py` to compare both routes on the current Windows scanner. Add `--generate --vanilla <directory>` to generate and compare Minecraft 26.4 start records from PrismLauncher, or use `--vanilla <directory>` to replay existing records.

### Runtime and builds

Use CUDA and Auto or Multi placement on Windows. The supported versions use bundled samplers for villages, ruined portals and several other structures. For unresolved cases, some exact coordinates and physical loot, the worker loads the corresponding local Minecraft version in a temporary world. Its first request can take several seconds.

Keep a Java 25 JDK and the matching PrismLauncher installation available. `HELIXSEED_JAVA25` sets the Java executable. `PRISM_ROOT` selects a PrismLauncher directory. If the default installation lacks a version, a local `GPULootSeedFinder/target/minecraft-26.3-root.txt` or `minecraft-26.4-root.txt` can point to that version's own root. Only use trusted local game libraries. The application does not bundle Minecraft.

Build GPULootSeedFinder and run `python cuda/build_village_climate.py` once for each value of `HELIXSEED_PROFILE` from 1 to 4 (default 4) before packaging. Keep all four `village26*.dll` files, the native scanner and the Java resources together. The [26.4 benchmark notes](benchmarks/26.4-hour/README.md) include example linked queries.

### Reproduce the vanilla comparisons

From the repository root, with the JDK on PATH and the corresponding game installed, run the following PowerShell commands.

```powershell
$env:HELIXSEED_TEST_VERSION = "26.4"
python benchmarks/verify_26_3_placement.py
python benchmarks/verify_consistency264.py --vanilla "$env:TEMP/helix-check" --generate
python benchmarks/verify_rings264.py "$env:TEMP/helix-check/rings-264.log"
python benchmarks/verify_modern_starts.py --dir "$env:TEMP/helix-check" --generate --worker --scanner native/scanner_native.exe
python benchmarks/verify_mixed_starts264.py --dir "$env:TEMP/helix-check" --generate --scanner native/scanner_native.exe
python benchmarks/verify_mixed_starts264.py --dir "$env:TEMP/helix-check" --other --generate --scanner native/scanner_native.exe
$env:HELIXSEED_TEST_VERSION = "26.3"
python benchmarks/verify_modern_starts.py --dir "$env:TEMP/helix-check" --seed -987654321012345 --generate --worker --scanner native/scanner_native.exe
python benchmarks/verify_mixed_starts264.py --dir "$env:TEMP/helix-check" --standalone --first -987654321012345 --generate --scanner native/scanner_native.exe
```

The first generation test reads vanilla chunks at `STRUCTURE_STARTS`. The range tests enumerate the candidate grids in the game and compare every returned seed. Omit `--generate` to replay existing fixture logs. See the [mixed structure checks](benchmarks/modern-structure-checks.md) for the tested ranges, chest examples and timings.

### Standalone ruined portal replay

After building GPULootSeedFinder, pass a world seed and the candidate chunk X and Z to the replay command. Add `nether` for the Nether.

```powershell
java -cp GPULootSeedFinder/target/GPULootSeedFinder-1.0-SNAPSHOT.jar GPULootSeedFinder.loot12111.RuinedPortal263 0 20 9
python benchmarks/verify_26_3_portal_port.py
```

The verification script uses stored vanilla inventories with HelixSeed's JAR alone. Set `HELIXSEED_JAVA25` to a Java 25 JDK executable to additionally open test chests in freshly generated vanilla worlds. The bundled sampler data can be regenerated with `benchmarks/extract_26_3_portal_data.py` and a local Vineflower 26.3 tree.

## Building on Windows

For a complete beta build, follow the [Windows build instructions](release/BUILD.md) for the required tools, pinned native libraries and Java dependencies. Run `./release/build-windows.ps1` from the repository root in PowerShell 7.4 or newer. The [installer guide](installer/README.md) covers packaging the source ZIP and building Setup.

For desktop development, run these commands from `ui-ts/` with the native runtime prepared. **`dist:win` is the only supported npm packaging target.**

```powershell
npm ci
npm run build       # Compile the frontend
npm start           # Launch Electron for development
npm run dist:win    # Package the Windows x64 desktop app
```

### Headless

The native scanner runs on its own:

```
native\scanner_native.exe --query-file query.json --scan-mode mixed --count 1000000
```

The command preview at the bottom of Builder shows the scanner arguments for the current search.

---

## Project structure

```
cuda/                   CUDA prefilter kernel + C wrapper (gpu_filter.dll)
native/                 C++ scanner core + CLI (scanner_native.exe)
ui-ts/                  Electron / TypeScript desktop UI
  src/main/             Electron main process
  src/preload/          Renderer ↔ main IPC bridge
  src/renderer/         Builder, Results, Telemetry
  src/shared/           Shared TypeScript contracts
  guide.html            In-app User Guide
  scripts/              Build / packaging helpers
  assets/               UI icons (HelixSeed.png, Seed.png, kofi-mug.webp)
cubiomes_26.1.2_fork/    Vendored cubiomes (MC 26.1.2)
kaptainwutax/           Vendored SeedFinding libraries
GPULootSeedFinder/      Vendored loot resolver
benchmarks/             Performance tests
tools/                  Dev helpers
```

---

## Performance presets

The sidebar **Presets** panel has two performance presets:

- **Max Performance** — pushes every engine knob: max batch, `max-throughput` execution, multi stage A, async GPU pipeline, `lightspeed` full coverage, automatic strict workers. Lightspeed disables seed sampling, candidate caps and survivor drops. This can take longer than sampled previews. It preserves the selected validation rules. Max Print only limits displayed results. Set Verified TXT to save every final match.
- **Smart Mode** — switches scan mode to `mixed` and applies Max Performance. The recommended "just go fast" setting.

---

## Credits

HelixSeed builds on the broader Minecraft seedfinding ecosystem.

- **cubiomes** — Cubitect and contributors. https://github.com/Cubitect/cubiomes
- **kaptainwutax SeedFinding libraries** — KaptainWutax and contributors.
- **GPULootSeedFinder** — Neil.

Thanks to the seedfinding community for years of research and tooling.

---

## Support

If HelixSeed is useful to you, you can support development on Ko-fi:

https://ko-fi.com/E1E41ZL4SR

There's a Ko-fi tab in the app's tabbar — click it twice to open the page.

---

## License

MIT License.

---

## Disclaimer

HelixSeed is an independent project and is not affiliated with Mojang or Minecraft.
