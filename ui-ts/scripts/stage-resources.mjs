import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const uiRoot = path.resolve(here, "..");
const repoRoot = path.resolve(uiRoot, "..");
const runtime = process.env.HELIXSEED_BETA === "1" ? path.join(repoRoot, "dist-beta", "runtime") : repoRoot;
const stageRoot = path.join(uiRoot, "package-resources");

const targetPlatform = process.env.STAGE_PLATFORM ?? "win32";
if (targetPlatform !== "win32") {
  throw new Error("This beta supports Windows packaging only. Run npm run dist:win.");
}

function platformNames(platform) {
  switch (platform) {
    case "win32":
      return {
        scannerExe: "scanner_native.exe",
        scannerCore: "scanner_core.dll",
        gpuFilter: "gpu_filter.dll",
        gpuFilterOpencl: "gpu_filter_opencl.dll",
        cubiomesLib: "lib.dll",
      };
    case "darwin":
      return {
        scannerExe: "scanner_native",
        scannerCore: "scanner_core.dylib",
        gpuFilter: "libgpu_filter.dylib",
        gpuFilterOpencl: "libgpu_filter_opencl.dylib",
        cubiomesLib: "lib.dylib",
      };
    case "linux":
      return {
        scannerExe: "scanner_native",
        scannerCore: "scanner_core.so",
        gpuFilter: "libgpu_filter.so",
        gpuFilterOpencl: "libgpu_filter_opencl.so",
        cubiomesLib: "lib.so",
      };
    default:
      throw new Error(`Unsupported stage platform: ${platform}`);
  }
}

function copyFile(src, dst) {
  fs.mkdirSync(path.dirname(dst), { recursive: true });
  fs.copyFileSync(src, dst);
}

function copyOptional(src, dst, label) {
  if (fs.existsSync(src)) {
    copyFile(src, dst);
    return true;
  }
  console.log(`[stage] Skipped optional ${label}: ${src} not found`);
  return false;
}

function copyDir(src, dst) {
  fs.rmSync(dst, { recursive: true, force: true });
  fs.cpSync(src, dst, { recursive: true, filter: file => !/\.(pdb|exp|lib|obj|log|tmp)$/i.test(file) });
}

function firstExisting(paths) {
  return paths.find((candidate) => fs.existsSync(candidate)) ?? null;
}

const names = platformNames(targetPlatform);

fs.rmSync(stageRoot, { recursive: true, force: true });
fs.mkdirSync(stageRoot, { recursive: true });

const scannerSrc = path.join(runtime, "native", names.scannerExe);
const coreSrc = path.join(runtime, "native", names.scannerCore);
if (!fs.existsSync(scannerSrc)) {
  throw new Error(`Native scanner missing: ${scannerSrc}. Build native first.`);
}
if (!fs.existsSync(coreSrc)) {
  throw new Error(`Scanner core library missing: ${coreSrc}. Build native first.`);
}
copyFile(scannerSrc, path.join(stageRoot, "native", names.scannerExe));
copyFile(coreSrc, path.join(stageRoot, "native", names.scannerCore));

if (targetPlatform === "win32") {
  for (const file of ["area.exe","area.map"]) {
    copyFile(path.join(file === "area.exe" ? runtime : repoRoot,"native",file),path.join(stageRoot,"native",file));
  }
}

// CUDA backend (required for Windows historically; optional elsewhere since
// most Linux/macOS machines won't have a CUDA build available).
const cudaSrc = firstExisting([
  path.join(repoRoot, "cuda", names.gpuFilter),
  path.join(repoRoot, names.gpuFilter),
]);
if (targetPlatform === "win32") {
  if (!cudaSrc) {
    throw new Error("CUDA backend missing. Run cuda/build_cuda.bat first.");
  }
  copyFile(cudaSrc, path.join(stageRoot, names.gpuFilter));
} else {
  if (cudaSrc) {
    copyFile(cudaSrc, path.join(stageRoot, names.gpuFilter));
  } else {
    console.log(`[stage] Skipped optional CUDA backend: ${names.gpuFilter} not found`);
  }
}

// OpenCL backend — bundled when available so the runtime can pick either.
const stageOpencl = !["0", "false", "off", "no"].includes(
  String(process.env.HELIXSEED_STAGE_OPENCL ?? "1").trim().toLowerCase()
);
const openclSrc = stageOpencl
  ? firstExisting([
      path.join(repoRoot, "opencl", names.gpuFilterOpencl),
      path.join(repoRoot, names.gpuFilterOpencl),
    ])
  : null;
if (openclSrc) {
  copyFile(openclSrc, path.join(stageRoot, names.gpuFilterOpencl));
} else if (!stageOpencl) {
  console.log("[stage] Skipped OpenCL backend by HELIXSEED_STAGE_OPENCL=0");
} else {
  console.log(`[stage] Skipped optional OpenCL backend: ${names.gpuFilterOpencl} not found`);
}

copyFile(path.join(uiRoot, "assets", "HelixSeed.png"), path.join(stageRoot, "HelixSeed.png"));

const cubiSrc = path.join(repoRoot, "cubiomes_26.1.2_fork", "lib", names.cubiomesLib);
if (!fs.existsSync(cubiSrc)) {
  throw new Error(`Cubiomes lib missing: ${cubiSrc}. Build cubiomes_26.1.2_fork first.`);
}
copyFile(cubiSrc, path.join(stageRoot, "cubiomes_26.1.2_fork", "lib", names.cubiomesLib));
copyFile(
  path.join(repoRoot, "cubiomes_26.1.2_fork", "src", "biomes.h"),
  path.join(stageRoot, "cubiomes_26.1.2_fork", "src", "biomes.h")
);

const lootTarget = path.join(runtime, "GPULootSeedFinder", "target");
const stagedLootTarget = path.join(stageRoot, "GPULootSeedFinder", "target");
const lootWorkerJar = "GPULootSeedFinder-1.0-SNAPSHOT.jar";
if (!fs.existsSync(path.join(lootTarget, lootWorkerJar))) {
  throw new Error("Loot worker JAR missing. Run the Maven package goal in GPULootSeedFinder first.");
}
copyDir(path.join(lootTarget, "classes"), path.join(stagedLootTarget, "classes"));
copyFile(path.join(lootTarget, lootWorkerJar), path.join(stagedLootTarget, lootWorkerJar));
// Local builds may opt into the developer's alternate Prism installations.
// Leave absolute machine paths out of portable builds.
if (runtime === repoRoot && process.env.HELIXSEED_STAGE_LOCAL_ROOTS === "1") {
  for (const version of ["26.1", "26.1.1", "26.1.2", "26.2", "26.3", "26.4", "26.4.1"]) {
    const file = `minecraft-${version}-root.txt`;
    const source = path.join(lootTarget, file);
    if (fs.existsSync(source)) copyFile(source, path.join(stagedLootTarget, file));
  }
}
// The native scanner starts Java from GPULootSeedFinder. Use the bundled dependencies.
fs.writeFileSync(path.join(stagedLootTarget, "runtime-classpath.txt"), `target/${lootWorkerJar}\n`);

console.log(`Staged HelixSeed resources for ${targetPlatform} in ${stageRoot}`);
