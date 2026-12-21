# HelixSeed 26.x profile checks

The mixed query requires both a village and a ruined portal within 64 blocks of the origin. Vanilla checks the two placements with the installed client and generates eligible starts. The comparison covers seeds 0 through 99,999 inclusive. Vanilla times exclude JVM and registry startup. Standalone HelixSeed times include process startup and export, using the median of three runs. All seed lists matched exactly.

| Version | Vanilla (s) | HelixSeed (s) | Verified matches | Warm GPU (seeds/s) |
|---|---:|---:|---:|---:|
| 26.1.1 | 17.948 | 0.193 | 10 | 4,557,968,240 |
| 26.1.2 | 17.794 | 0.169 | 10 | 4,651,595,497 |
| 26.2 | 16.410 | 0.170 | 10 | 4,276,647,793 |
| 26.3 | 5.791 | 0.166 | 10 | 3,290,523,621 |
| 26.4 | 6.168 | 0.171 | 10 | 4,228,025,892 |

Warm GPU rates are the median of three 100-million-seed searches per version on the RTX 5060 Ti using the persistent desktop scanner. Only the first 100,000 seeds were compared with vanilla. Timing results depend on search radius, hardware and filters.

## Additional checks

The 256-block checks used seeds 0–511 per version and 0–2,047 for 26.2. The scanner matched every village, ruined portal and desert pyramid seed list. Spawn chunks and biome IDs at (0, 64, 0) and (−731, −40, 805) matched for all 4,096 version-seed pairs. The app also completed a 512-seed village scan after switching to each version in one session.

These checks do not cover every structure, rare climate ties, block-level spawn adjustment, physical chest contents or terrain columns. Exact physical checks still need the corresponding PrismLauncher game installation.

Run `python benchmarks/verify_profiles.py` with Java 25 to repeat the 100,000-seed comparison and the smaller 64-block checks.
