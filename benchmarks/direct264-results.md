# HelixSeed 26.4 mixed-mode benchmarks

Measured on 14 December 2026 on an NVIDIA GeForce RTX 5060 Ti. The reference is the previous 26.4-skip Windows package. The candidate is 26.4-direct. All numbers are wall-clock millions of input seeds per second from process launch through exit, including initialization. Three runs per build, alternating which build ran first. Exact mixed mode, balanced batches, multi placement, surrogate off, candidate caps disabled, lift64 output, one printed result, no file export for timing. Start seed 51564531114733.

| Query in blocks | Range size | Reference runs | Direct runs | Median gain |
|---|---:|---|---|---:|
| Village within 96 of origin | 10M | 1.945, 1.986, 1.894 | 12.865, 12.712, 13.035 | 6.61x |
| Village within 96 and ruined portal within 80 of origin | 100M | 29.895, 30.063, 30.959 | 81.735, 81.456, 82.538 | 2.72x |
| Ruined portal within 80 of origin | 5M | 1.761, 1.695, 1.692 | 5.455, 5.441, 5.478 | 3.22x |
| Abandoned village within 96 of origin | 10M | 1.559, 1.592, 1.592 | 29.258, 30.187, 29.978 | 18.83x |
| Village within 96 of origin, portal within 240 of village | 10M | 3.047, 3.053, 3.192 | 12.490, 12.708, 12.930 | 4.16x |

## Reproduce

From the repository root in PowerShell, run

```powershell
$env:HELIXSEED_SCANNER = (Resolve-Path dist-ts/26.4-direct/HelixSeed-win32-x64/resources/native/scanner_native.exe).Path
python benchmarks/verify_direct264.py --scanner $env:HELIXSEED_SCANNER --baseline dist-ts/26.4-skip/HelixSeed-win32-x64/resources/native/scanner_native.exe --bench
python benchmarks/verify_linked_starts.py
```

The first script compares complete sorted lists in ten one-million-seed tests before timing. Additional saved-result checks matched 51,712 starter IDs over 100M seeds and 2,420 abandoned village IDs over 10M seeds. These comparisons use the previous scanner. Separate vanilla 26.4 tests used the installed game and existing RangeOracle264 logs. The new scanner matched the 195 and 599 village IDs and the 966 portal IDs across three 100k ranges. All five linked cases matched the vanilla coordinate joins. The abandoned village with either smith matched all eight vanilla IDs over 100k seeds, taking 21.1 seconds with building inspection.

On a separate 1M-seed range beginning at 9876543210, disabling the direct path reproduced all 12,419 village IDs, 494 starter IDs and 41,372 portal IDs. This exercises the Java fallback on the new tables.

## Scope

The 26.4 Windows CUDA path handles village and Overworld ruined portal generation, including linked starts. It keeps Java for unresolved ties, building inspection and loot. The native validator checks the embedded terrain and village data fingerprint, and uses the Java validator if the CUDA call fails. Set HELIXSEED_DISABLE_DIRECT=1 to compare the Java transport with the same CUDA tables. The grid generator checks every surface cell for a unique covering climate box. Do not reuse the tables or start footprints for other versions without validating their data.
