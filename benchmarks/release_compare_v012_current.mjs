import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { performance } from "node:perf_hooks";
import { fileURLToPath } from "node:url";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const oldRoot = "C:\\Users\\David\\Documents\\HelixSeed-bench-v012";
const currentRoot = repoRoot;

const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\..+$/, "").replace("T", "-");
const outRoot = path.join(repoRoot, "logs", `release-benchmark-v012-current-${stamp}`);
fs.mkdirSync(outRoot, { recursive: true });

const builds = [
  {
    id: "v0.1.2",
    root: oldRoot,
    commit: "73aa5e6",
    exe: path.join(oldRoot, "dist-ts", "HelixSeed-win32-x64", "resources", "native", "scanner_native.exe"),
  },
  {
    id: "current",
    root: currentRoot,
    commit: "168777e",
    exe: path.join(currentRoot, "dist-ts", "HelixSeed-win32-x64", "resources", "native", "scanner_native.exe"),
  },
];

const queries = {
  placementVillage: path.join(repoRoot, "benchmarks", "bench_village_placement.json"),
  placementVillagePortal: path.join(repoRoot, "benchmarks", "bench_village_portal_placement_only.json"),
  mansion: path.join(repoRoot, "logs", "mode-first-stream", "20260625-post-first-result-parity-smoke", "queries", "mansion-r4096.json"),
  villagePortal: path.join(repoRoot, "logs", "mode-first-stream", "20260625-post-first-result-parity-smoke", "queries", "village-plus-ruined-portal.json"),
  ruinedPortalGold: path.join(repoRoot, "logs", "mode-first-stream", "20260625-post-first-result-parity-smoke", "queries", "ruined-portal-gold-loot.json"),
};

const benches = [
  {
    id: "placement-village-cuda-1t",
    label: "Placement: village r50, CUDA, 1T seeds",
    query: queries.placementVillage,
    scanMode: "placement",
    count: "1000000000000",
    maxPrint: "0",
    backend: "cuda",
    timeoutMs: 180000,
  },
  {
    id: "placement-village-portal-cuda-1t",
    label: "Placement: village + ruined portal r64, CUDA, 1T seeds",
    query: queries.placementVillagePortal,
    scanMode: "placement",
    count: "1000000000000",
    maxPrint: "0",
    backend: "cuda",
    timeoutMs: 180000,
  },
  {
    id: "placement-village-portal-opencl-10b",
    label: "Placement: village + ruined portal r64, OpenCL, 10B seeds",
    query: queries.placementVillagePortal,
    scanMode: "placement",
    count: "10000000000",
    maxPrint: "0",
    backend: "opencl",
    timeoutMs: 180000,
  },
  {
    id: "first-mansion-strict",
    label: "First verified seed: mansion r4096, strict",
    query: queries.mansion,
    scanMode: "strict",
    count: "32768",
    maxPrint: "1",
    backend: "cuda",
    streamSeeds: true,
    timeoutMs: 120000,
  },
  {
    id: "first-village-portal-mixed",
    label: "First verified seed: village + ruined portal, mixed",
    query: queries.villagePortal,
    scanMode: "mixed",
    count: "32768",
    maxPrint: "1",
    backend: "cuda",
    streamSeeds: true,
    timeoutMs: 120000,
  },
  {
    id: "strict-ruined-portal-gold-loot",
    label: "Strict loot: ruined portal gold_ingot:1, 1024 seeds",
    query: queries.ruinedPortalGold,
    scanMode: "strict",
    count: "1024",
    maxPrint: "20",
    backend: "cuda",
    timeoutMs: 120000,
  },
];

function parseNumber(text) {
  if (!text) return null;
  const value = Number(String(text).replaceAll(",", ""));
  return Number.isFinite(value) ? value : null;
}

function parseStageTimings(line) {
  const match = line.match(/Stage timings: gpu=([\d.]+)s.*strict=([\d.]+)s.*java_worldgen=([\d.]+)s.*sculpt=([\d.]+)s.*loot=([\d.]+)s/);
  if (!match) return null;
  return {
    gpuSec: Number(match[1]),
    strictSec: Number(match[2]),
    javaWorldgenSec: Number(match[3]),
    sculptSec: Number(match[4]),
    lootSec: Number(match[5]),
  };
}

async function runBench(build, bench) {
  const outDir = path.join(outRoot, build.id);
  fs.mkdirSync(outDir, { recursive: true });
  const stdoutPath = path.join(outDir, `${bench.id}.stdout.txt`);
  const stderrPath = path.join(outDir, `${bench.id}.stderr.txt`);
  const args = [
    "--query-file", bench.query,
    "--scan-mode", bench.scanMode,
    "--count", bench.count,
    "--start", "0",
    "--max-print", bench.maxPrint,
    "--mc-version", "26.1.2",
    "--batch-size", "max",
    "--execution-mode", "max-throughput",
    "--gpu-backend", bench.backend,
    "--gpu-pipeline", "async",
    "--compiled-stage-a-mode", "multi",
    "--progress-interval", "1",
    "--terminal-mode",
    "--completeness", "approximate",
  ];
  if (bench.streamSeeds) {
    args.push("--stream-seeds");
  }

  let stdout = "";
  let stderr = "";
  let lastProgress = null;
  let throughput = null;
  let elapsedTextSec = null;
  let gpuHits = null;
  let cpuHits = null;
  let mismatches = null;
  let firstSeed = null;
  let stageTimings = null;
  const started = performance.now();

  await new Promise((resolve) => {
    const child = spawn(build.exe, args, {
      cwd: path.dirname(build.exe),
      windowsHide: true,
      env: { ...process.env },
    });
    const timer = setTimeout(() => {
      stderr += `\n[TIMEOUT] killed after ${bench.timeoutMs}ms\n`;
      child.kill();
    }, bench.timeoutMs);

    function consume(text, isErr) {
      if (isErr) stderr += text;
      else stdout += text;
      for (const line of text.split(/\r?\n/)) {
        const seedMatch = line.match(/SEED_FOUND.*raw=([^\s]+)/);
        if (seedMatch && !firstSeed) {
          firstSeed = {
            seed: seedMatch[1],
            seconds: (performance.now() - started) / 1000,
          };
        }
        const progressAt = line.indexOf("UI_PROGRESS ");
        if (progressAt >= 0) {
          const jsonText = line.slice(progressAt + "UI_PROGRESS ".length).trim();
          try {
            lastProgress = JSON.parse(jsonText);
          } catch {
          }
        }
        const rateMatch = line.match(/Throughput:\s*([\d,]+)\s*seeds\/sec/);
        if (rateMatch) throughput = parseNumber(rateMatch[1]);
        const elapsedMatch = line.match(/Elapsed:\s*([\d.]+)s/);
        if (elapsedMatch) elapsedTextSec = Number(elapsedMatch[1]);
        const gpuMatch = line.match(/GPU hits:\s*([\d,]+)/);
        if (gpuMatch) gpuHits = parseNumber(gpuMatch[1]);
        const cpuMatch = line.match(/CPU hits \(verified\):\s*([\d,]+)/);
        if (cpuMatch) cpuHits = parseNumber(cpuMatch[1]);
        const mismatchMatch = line.match(/GPU\/CPU mismatches:\s*([\d,]+)/);
        if (mismatchMatch) mismatches = parseNumber(mismatchMatch[1]);
        const parsedTimings = parseStageTimings(line);
        if (parsedTimings) stageTimings = parsedTimings;
      }
    }

    child.stdout.on("data", (chunk) => consume(String(chunk), false));
    child.stderr.on("data", (chunk) => consume(String(chunk), true));
    child.on("close", (code) => {
      clearTimeout(timer);
      fs.writeFileSync(stdoutPath, stdout);
      fs.writeFileSync(stderrPath, stderr);
      resolve(code);
    });
  });

  const elapsedWallSec = (performance.now() - started) / 1000;
  return {
    build: build.id,
    commit: build.commit,
    bench: bench.id,
    label: bench.label,
    scanner: build.exe,
    query: bench.query,
    scanMode: bench.scanMode,
    backend: bench.backend,
    count: bench.count,
    mcVersion: "26.1.2",
    throughputSeedsPerSec: throughput ?? lastProgress?.rate_sps ?? null,
    placementSeedsPerSec: lastProgress?.raw_placement_seeds_per_sec || lastProgress?.placement_rate_sps || throughput || null,
    gpuHits: gpuHits ?? lastProgress?.gpu_hits ?? null,
    cpuHits: cpuHits ?? lastProgress?.cpu_hits ?? null,
    mismatches: mismatches ?? lastProgress?.mismatches ?? null,
    firstSeed,
    elapsedTextSec,
    elapsedWallSec,
    stageTimings: stageTimings ?? (lastProgress ? {
      gpuSec: lastProgress.gpu_sec,
      strictSec: lastProgress.strict_sec,
      javaWorldgenSec: lastProgress.java_worldgen_sec,
      sculptSec: lastProgress.sculpt_sec,
      lootSec: lastProgress.loot_sec,
    } : null),
    stdoutPath,
    stderrPath,
  };
}

const results = [];
for (const bench of benches) {
  for (const build of builds) {
    if (!fs.existsSync(build.exe)) {
      throw new Error(`Missing scanner for ${build.id}: ${build.exe}`);
    }
    console.log(`[bench] ${build.id}: ${bench.label}`);
    const result = await runBench(build, bench);
    results.push(result);
    const speed = result.placementSeedsPerSec ?? result.throughputSeedsPerSec;
    const first = result.firstSeed ? ` first=${result.firstSeed.seed} @ ${result.firstSeed.seconds.toFixed(3)}s` : "";
    console.log(`[bench] done ${build.id}/${bench.id}: ${Math.round(speed ?? 0).toLocaleString()} seeds/sec${first}`);
  }
}

const summary = { generatedAt: new Date().toISOString(), outRoot, builds, benches, results };
fs.writeFileSync(path.join(outRoot, "summary.json"), JSON.stringify(summary, null, 2));
console.log(`[bench] summary ${path.join(outRoot, "summary.json")}`);
