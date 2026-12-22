HelixSeed 0.9.0-beta.3 | Windows x64 | Portable public beta

NOT AN OFFICIAL MINECRAFT PRODUCT. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT.

Updates
HelixSeed checks GitHub at startup. Choose Later or Update and restart. Updates require write access to the parent folder. Keep HelixSeed in its own folder. The previous installation stays in .helix-update-*/previous.

Getting started
1. Extract the entire ZIP into a writable folder. Keep the resources folder beside HelixSeed.exe.
2. Launch HelixSeed.exe. This beta is unsigned. Verify the SHA-256 checksum against the one supplied by the distributor before running it.
3. Choose your installed Minecraft Java Edition version. Start with a small Mixed scan.
4. Middle-click a result to inspect structures. Double-click a structure for a local preview.

Requirements
- Windows 10 or 11 x64. Primary target is Windows 11 with an NVIDIA GPU and a current CUDA-compatible driver. The 26.x CUDA workers target compute capability 7.5 or newer. The CUDA Toolkit is not required for scanning.
- Install the Microsoft Visual C++ x64 Redistributable for Visual Studio 2015 or later if missing. https://aka.ms/vs/17/release/vc_redist.x64.exe
- Install a 64-bit JDK 25 for Java-assisted features. Make java.exe available on PATH. Set HELIXSEED_JAVA25 to its full path if necessary.
- For game-backed checks install and launch your selected version in PrismLauncher. Set PRISM_ROOT if using a custom Prism installation. Minecraft and Java are not bundled.
- Supported profiles cover 26.1, 26.1.1, 26.1.2, 26.2, 26.3, 26.4 and 26.4.1.
- GPU support varies by query. Do not assume OpenCL supports CUDA-only filters.

Known limitations
Placement checks can return candidates that do not generate. Mixed stronghold eye checks use a GPU prediction. Terrain, overlapping structures and biome ties can affect results. Use Strict to confirm important portals. Physical loot and other world checks may need Java and local game files. The 64x64 preview is an approximation.
This release uses the previous stronghold algorithm. The experimental fast-eye search is excluded.
Settings, saved searches and caches may persist in your Windows profile. Back up important results before testing.

Reporting problems
Use the project's GitHub Issues page. Include beta version, Windows version, GPU, driver, game version, mode, a small query, seed range, and expected and actual results. Remove personal paths and private seeds before sharing logs.
https://github.com/HelixSeed-MC/HelixSeed/issues

Read CHANGELOG.txt and notices for credits and license information.
