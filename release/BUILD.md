# Windows beta build

Use PowerShell 7.4 or newer and a trusted Windows x64 checkout. Run `./release/build-windows.ps1` from the repository root. This produces the portable test ZIP and its checksum under `dist-beta`. The manual GitHub workflow invokes the same script. It has no upload or release step. The workflow needs a trusted interactive Windows runner carrying the `helixseed-beta` label. Run only on reviewed branches.

## Build inputs

- Use Node 24, Python 3.14, Zig 0.17.1, JDK 25 with JAVA_HOME set, and CUDA Toolkit 13.5 with CUDA_PATH set. Use an NVIDIA test machine. The graphics driver and VC++ x64 runtime must be available.
- Keep a reviewed Maven cache at `~/.m2/repository` or set HELIXSEED_M2 to a local copy. The required artifact names and hashes are in java-deps.json. The worker compiles only the desktop entry points against these dependencies. It does not redistribute the legacy shaded JAR.
- The placement CUDA and OpenCL DLLs, Cubiomes library and viewer map are pinned inputs. Keep the four files in runtime-lock.json at those relative paths or under HELIXSEED_INPUTS on the build machine, outside the checkout. The build rejects missing or changed files. For intentional updates rebuild from cuda/build_cuda.bat, opencl/build_opencl.bat, cubiomes_26.1.2_fork/build_windows.bat and native/build_area_map.py respectively, then review the new hashes. The viewer map generator needs a local Prism 26.4 installation and nbtlib.
- Start from a clean checkout. Use a fresh output directory for each candidate. Keep private keys, game installations and personal paths outside the checkout.
- Review README.txt, notices, the changelog and version fields on each release. Ensure any changes to dependency versions are covered by the included notices.

## Pre-publication checks

1. Run the package smoke tests. The isolated test extracts the ZIP outside the checkout, checks its checksum, tests Java worker startup, disables Java and checks all seven GPU profiles. The separate desktop test opens the packaged UI with a fresh settings directory.
2. On another Windows x64 installation without development tools, test extraction, startup, a Mixed scan, stopping and restarting, saving results, the preview and an unsupported configuration. Install a JDK and Prism and verify physical loot with a known world.
3. This candidate is unsigned. If using a trusted publisher identity later, sign the binaries before archiving, verify the signatures and regenerate the checksum. Never include a private key with the release.
4. Review the final artifacts and the changelog before a separate manual publication decision.

## Source ZIP

Run `python release/archive-source.py` from a checkout. It archives the Git index, so stage the source intended for distribution first. The ZIP and checksum appear under `dist-beta`. The installer executable is a separate artifact.
