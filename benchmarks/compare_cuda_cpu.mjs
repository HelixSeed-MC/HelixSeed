#!/usr/bin/env node

import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const defaultScanner = path.join(
  repoRoot,
  "native",
  process.platform === "win32" ? "scanner_native.exe" : "scanner_native",
);

const SEED_LOSS_COUNTER_FIELDS = [
  "output_cap_drops",
  "survivor_cap_drops",
  "queue_drops",
  "adaptive_drops",
  "dropped_survivors",
];

const LOSS_COUNTER_FIELDS = [
  ...SEED_LOSS_COUNTER_FIELDS,
  "candidate_cap_prunes",
  "cap_pruned",
];

const TELEMETRY_FIELDS = [
  "processed",
  "total",
  "logical_seeds_requested",
  "physical_seeds_checked",
  "sampled_skipped_seeds",
  "placement_sample_stride",
  "gpu_total_hits",
  "gpu_emitted_survivors",
  "gpu_hits",
  "cpu_candidate_inputs",
  "cpu_hits",
  "stage_a_survivors",
  "stage_a5_survivors",
  "stage_b_structure_survivors",
  "stage_c_biome_survivors",
  "stage_a_rejects",
  "stage_a5_rejects",
  "stage_b_exact_rejects",
  "stage_c_biome_rejects",
  "mismatches",
  "biome_rejected",
  "sculpt_rejected",
  "java_worldgen_rejected",
  "loot_rejected",
  ...LOSS_COUNTER_FIELDS,
  "queue_full_events",
  "queue_size",
  "queue_capacity",
];

function usage() {
  return `Usage:
  node benchmarks/compare_cuda_cpu.mjs \\
    --query <query.json> --start <seed> --count <count> --output <directory> \\
    [--batch-size <fixed-count>] [--scanner <scanner_native.exe>] \\
    [--run-name <name>] [--strict-workers <n>] [--upper16 <0..65535>] \\
    [--output-mode <raw|lift64>] [--timeout-seconds <n>]

Runs the same normalized, native-lossless query through:
  1. CPU reference: compiled Stage A gpu-off, sync pipeline
  2. CUDA sync:     compiled Stage A multi, sync pipeline
  3. CUDA async:    compiled Stage A multi, async pipeline

The query copy is forced to candidate_cap_mode=none, strict_surrogate=off,
and approximate completeness with Java structure validation off. Coverage and
all loss counters must still prove the run was exhaustive. Minecraft version is
pinned to 26.1.2. Each invocation creates a unique child directory under
--output and never overwrites an earlier run.

Other options:
  --self-test      Test 64-bit seed sorting, hashing, diffs, and normalization.
  --help           Show this help.
`;
}

function parseArgs(argv) {
  const options = {
    batchSize: "1000000",
    scanner: defaultScanner,
    strictWorkers: "0",
    timeoutSeconds: 900,
    outputMode: "raw",
    upper16: null,
    runName: null,
    selfTest: false,
    help: false,
  };
  const valueOptions = new Map([
    ["--query", "query"],
    ["--query-file", "query"],
    ["--start", "start"],
    ["--count", "count"],
    ["--output", "output"],
    ["--batch-size", "batchSize"],
    ["--scanner", "scanner"],
    ["--run-name", "runName"],
    ["--strict-workers", "strictWorkers"],
    ["--upper16", "upper16"],
    ["--output-mode", "outputMode"],
    ["--timeout-seconds", "timeoutSeconds"],
  ]);

  for (let index = 0; index < argv.length; index += 1) {
    const argument = argv[index];
    if (argument === "--help" || argument === "-h") {
      options.help = true;
      continue;
    }
    if (argument === "--self-test") {
      options.selfTest = true;
      continue;
    }
    const equals = argument.indexOf("=");
    const optionName = equals >= 0 ? argument.slice(0, equals) : argument;
    const target = valueOptions.get(optionName);
    if (!target) {
      throw new Error(`Unknown argument: ${argument}`);
    }
    const value = equals >= 0 ? argument.slice(equals + 1) : argv[++index];
    if (value == null || value === "") {
      throw new Error(`Missing value for ${optionName}`);
    }
    options[target] = value;
  }
  return options;
}

function canonicalUnsigned(name, value, { positive = false } = {}) {
  if (typeof value !== "string" || !/^\d+$/u.test(value)) {
    throw new Error(`${name} must be an unsigned decimal integer, got: ${value}`);
  }
  const parsed = BigInt(value);
  if (positive && parsed === 0n) {
    throw new Error(`${name} must be greater than zero.`);
  }
  if (parsed > 0xffffffffffffffffn) {
    throw new Error(`${name} exceeds uint64: ${value}`);
  }
  return parsed.toString();
}

function validateOptions(options) {
  for (const required of ["query", "start", "count", "output"]) {
    if (!options[required]) {
      throw new Error(`Missing required --${required}.`);
    }
  }
  options.query = path.resolve(options.query);
  options.output = path.resolve(options.output);
  options.scanner = path.resolve(options.scanner);
  options.start = canonicalUnsigned("--start", options.start);
  options.count = canonicalUnsigned("--count", options.count, { positive: true });
  options.batchSize = canonicalUnsigned("--batch-size", options.batchSize, { positive: true });
  options.strictWorkers = canonicalUnsigned("--strict-workers", String(options.strictWorkers));
  if (BigInt(options.strictWorkers) > 1024n) {
    throw new Error("--strict-workers must be between 0 and 1024.");
  }
  if (options.upper16 != null) {
    options.upper16 = canonicalUnsigned("--upper16", String(options.upper16));
    if (BigInt(options.upper16) > 65535n) {
      throw new Error("--upper16 must be between 0 and 65535.");
    }
  }
  if (!new Set(["raw", "lift64"]).has(options.outputMode)) {
    throw new Error("--output-mode must be raw or lift64.");
  }
  options.timeoutSeconds = Number(options.timeoutSeconds);
  if (!Number.isFinite(options.timeoutSeconds) || options.timeoutSeconds <= 0) {
    throw new Error("--timeout-seconds must be a positive number.");
  }
  if (!fs.existsSync(options.query)) {
    throw new Error(`Query file not found: ${options.query}`);
  }
  if (!fs.existsSync(options.scanner)) {
    throw new Error(`Scanner not found: ${options.scanner}`);
  }
}

function sha256File(file) {
  const hash = crypto.createHash("sha256");
  hash.update(fs.readFileSync(file));
  return hash.digest("hex");
}

function sha256Seeds(seeds) {
  const hash = crypto.createHash("sha256");
  for (const seed of seeds) {
    hash.update(seed.toString());
    hash.update("\n");
  }
  return hash.digest("hex");
}

function normalizeQuery(query, strictWorkers) {
  const normalized = structuredClone(query);
  normalized.safety = {
    ...(normalized.safety ?? {}),
    completeness: "approximate",
  };
  normalized.performance = {
    ...(normalized.performance ?? {}),
    strict_workers: Number(strictWorkers),
    candidate_cap_mode: "none",
    strict_surrogate: "off",
    execution_mode: "max-throughput",
    compiled_stage_a_mode: "multi",
    gpu_pipeline: "sync",
    gpu_backend: "cuda",
  };
  return normalized;
}

function parseQueryJson(text) {
  return JSON.parse(text.replace(/^\uFEFF/u, ""));
}

function timestamp() {
  return new Date().toISOString().replace(/[-:]/gu, "").replace("T", "-").replace("Z", "");
}

function safeName(value) {
  const safe = value.replace(/[^A-Za-z0-9._-]+/gu, "-").replace(/^-+|-+$/gu, "");
  return safe || "run";
}

function createUniqueRunDirectory(outputRoot, preferredName) {
  fs.mkdirSync(outputRoot, { recursive: true });
  for (let suffix = 0; suffix < 10000; suffix += 1) {
    const name = suffix === 0 ? preferredName : `${preferredName}-${suffix + 1}`;
    const candidate = path.join(outputRoot, name);
    try {
      fs.mkdirSync(candidate);
      return candidate;
    } catch (error) {
      if (error?.code !== "EEXIST") {
        throw error;
      }
    }
  }
  throw new Error(`Could not reserve a run directory under ${outputRoot}`);
}

function quoteJsonIntegers(jsonText) {
  let output = "";
  let inString = false;
  let escaped = false;
  for (let index = 0; index < jsonText.length;) {
    const character = jsonText[index];
    if (inString) {
      output += character;
      index += 1;
      if (escaped) {
        escaped = false;
      } else if (character === "\\") {
        escaped = true;
      } else if (character === "\"") {
        inString = false;
      }
      continue;
    }
    if (character === "\"") {
      inString = true;
      output += character;
      index += 1;
      continue;
    }
    if (character === "-" || /\d/u.test(character)) {
      let end = index + 1;
      while (end < jsonText.length && /[0-9eE+.\-]/u.test(jsonText[end])) {
        end += 1;
      }
      const token = jsonText.slice(index, end);
      output += /^-?\d+$/u.test(token) ? `"${token}"` : token;
      index = end;
      continue;
    }
    output += character;
    index += 1;
  }
  return output;
}

function parseJsonPreservingIntegers(jsonText) {
  return JSON.parse(quoteJsonIntegers(jsonText));
}

function parseTaggedJson(line, tag) {
  const at = line.indexOf(tag);
  if (at < 0) {
    return null;
  }
  const jsonText = line.slice(at + tag.length).trim();
  try {
    return parseJsonPreservingIntegers(jsonText);
  } catch {
    return null;
  }
}

function parseScannerOutput(output) {
  let runtime = null;
  let planStart = null;
  let planEnd = null;
  let finalProgress = null;
  let elapsedSeconds = null;
  let throughputSeedsPerSecond = null;
  for (const line of output.split(/\r?\n/u)) {
    runtime = parseTaggedJson(line, "RUNTIME_DIAGNOSTICS ") ?? runtime;
    planStart = parseTaggedJson(line, "PLAN_DIAGNOSTICS_START ") ?? planStart;
    planEnd = parseTaggedJson(line, "PLAN_DIAGNOSTICS_END ") ?? planEnd;
    finalProgress = parseTaggedJson(line, "UI_PROGRESS ") ?? finalProgress;
    const elapsed = /Elapsed:\s*([0-9.]+)s/u.exec(line);
    if (elapsed) {
      elapsedSeconds = Number(elapsed[1]);
    }
    const throughput = /Throughput:\s*([0-9,]+)\s*seeds\/sec/u.exec(line);
    if (throughput) {
      throughputSeedsPerSecond = throughput[1].replaceAll(",", "");
    }
  }
  return { runtime, planStart, planEnd, finalProgress, elapsedSeconds, throughputSeedsPerSecond };
}

function loadSeedSet(rawFile, legDirectory) {
  const rawLines = fs.existsSync(rawFile)
    ? fs.readFileSync(rawFile, "utf8").split(/\r?\n/u).map((line) => line.trim()).filter(Boolean)
    : [];
  const counts = new Map();
  for (const raw of rawLines) {
    if (!/^[+-]?\d+$/u.test(raw)) {
      throw new Error(`Invalid seed in ${rawFile}: ${raw}`);
    }
    const seed = BigInt(raw);
    counts.set(seed, (counts.get(seed) ?? 0) + 1);
  }
  const sorted = [...counts.keys()].sort((left, right) => (left < right ? -1 : left > right ? 1 : 0));
  const duplicateRows = [...counts.entries()]
    .filter(([, count]) => count > 1)
    .sort(([left], [right]) => (left < right ? -1 : left > right ? 1 : 0));
  const sortedFile = path.join(legDirectory, "seeds.sorted.txt");
  const duplicatesFile = path.join(legDirectory, "seed-duplicates.txt");
  fs.writeFileSync(sortedFile, sorted.length > 0 ? `${sorted.join("\n")}\n` : "", "utf8");
  fs.writeFileSync(
    duplicatesFile,
    duplicateRows.length > 0
      ? `${duplicateRows.map(([seed, count]) => `${seed}\t${count}`).join("\n")}\n`
      : "",
    "utf8",
  );
  return {
    sorted,
    rawCount: rawLines.length,
    uniqueCount: sorted.length,
    duplicateCount: rawLines.length - sorted.length,
    hash: sha256Seeds(sorted),
    rawFile,
    sortedFile,
    duplicatesFile,
  };
}

function exactInteger(object, field, fallback = "0") {
  const value = object?.[field];
  if (typeof value === "string" && /^-?\d+$/u.test(value)) {
    return BigInt(value);
  }
  if (typeof value === "number" && Number.isSafeInteger(value)) {
    return BigInt(value);
  }
  return BigInt(fallback);
}

function decimalRatio(numerator, denominator, digits = 6) {
  if (denominator === 0n) {
    return null;
  }
  const negative = (numerator < 0n) !== (denominator < 0n);
  let n = numerator < 0n ? -numerator : numerator;
  const d = denominator < 0n ? -denominator : denominator;
  const whole = n / d;
  n %= d;
  const scale = 10n ** BigInt(digits);
  const fraction = (n * scale) / d;
  return `${negative ? "-" : ""}${whole}.${fraction.toString().padStart(digits, "0")}`;
}

function telemetrySnapshot(finalProgress) {
  const telemetry = {};
  for (const field of TELEMETRY_FIELDS) {
    if (finalProgress?.[field] != null) {
      telemetry[field] = finalProgress[field];
    }
  }
  for (const field of [
    "scan_lane",
    "lossless_ok",
    "scan_mode",
    "completeness",
    "gpu_pipeline",
    "gpu_backend",
    "gpu_filter_path",
    "java_vanilla_validation",
    "validation_authority",
    "mc_version_token",
    "data_authority",
    "done",
    "rate_sps",
    "raw_placement_seeds_per_sec",
    "placement_rate_sps",
    "gpu_sec",
    "strict_sec",
    "java_worldgen_sec",
    "sculpt_sec",
    "loot_sec",
    "gpu_batch_kernel_ms",
    "gpu_host_gap_ms",
    "gpu_pipeline_fill_percent",
  ]) {
    if (finalProgress?.[field] != null) {
      telemetry[field] = finalProgress[field];
    }
  }
  return telemetry;
}

function relativeTo(base, file) {
  return path.relative(base, file);
}

function runLeg({ leg, normalizedQueryFile, options, runDirectory }) {
  const legDirectory = path.join(runDirectory, leg.id);
  fs.mkdirSync(legDirectory);
  const rawSeedsFile = path.join(legDirectory, "seeds.raw.txt");
  const stdoutFile = path.join(legDirectory, "stdout.txt");
  const stderrFile = path.join(legDirectory, "stderr.txt");
  const args = [
    "--query-file", normalizedQueryFile,
    "--start", options.start,
    "--count", options.count,
    "--scan-mode", "strict",
    "--batch-size", options.batchSize,
    "--max-print", "0",
    "--mc-version", "26.1.2",
    "--strict-workers", options.strictWorkers,
    "--output-mode", options.outputMode,
    "--execution-mode", "max-throughput",
    "--compiled-stage-a-mode", leg.stageAMode,
    "--gpu-backend", "cuda",
    "--gpu-pipeline", leg.pipeline,
    "--java-cubiomes-validation", "off",
    "--completeness", "approximate",
    "--mixed-survivor-cap", "0",
    "--mixed-adaptive-throttling", "off",
    "--plan-diagnostics",
    "--terminal-mode",
    "--progress-interval", "1",
    "--save-txt", rawSeedsFile,
  ];
  if (options.upper16 != null) {
    args.push("--upper16", options.upper16);
  }
  fs.writeFileSync(
    path.join(legDirectory, "command.json"),
    `${JSON.stringify({ executable: options.scanner, args, cwd: repoRoot }, null, 2)}\n`,
    "utf8",
  );

  const started = process.hrtime.bigint();
  const result = spawnSync(options.scanner, args, {
    cwd: repoRoot,
    encoding: "utf8",
    maxBuffer: 256 * 1024 * 1024,
    timeout: Math.round(options.timeoutSeconds * 1000),
    windowsHide: true,
    env: { ...process.env },
  });
  const wallSeconds = Number(process.hrtime.bigint() - started) / 1e9;
  const stdout = result.stdout ?? "";
  const stderr = result.stderr ?? "";
  fs.writeFileSync(stdoutFile, stdout, "utf8");
  fs.writeFileSync(stderrFile, stderr, "utf8");
  if (result.error) {
    throw new Error(`${leg.id} failed to launch or timed out: ${result.error.message}`);
  }
  if (result.status !== 0) {
    const tail = `${stdout}\n${stderr}`.split(/\r?\n/u).slice(-20).join(" | ");
    throw new Error(`${leg.id} exited ${result.status}: ${tail}`);
  }

  const parsed = parseScannerOutput(`${stdout}\n${stderr}`);
  if (!parsed.runtime) {
    throw new Error(`${leg.id}: missing RUNTIME_DIAGNOSTICS`);
  }
  if (!parsed.finalProgress) {
    throw new Error(`${leg.id}: missing UI_PROGRESS`);
  }
  const seedSet = loadSeedSet(rawSeedsFile, legDirectory);
  const assertions = [];
  const check = (condition, message) => {
    if (!condition) {
      assertions.push(message);
    }
  };
  const final = parsed.finalProgress;
  const expectedCount = BigInt(options.count);
  check(String(parsed.runtime.gpu_backend).toLowerCase() === "cuda", "resolved GPU backend is not CUDA");
  check(typeof parsed.runtime.gpu_filter_path === "string" && parsed.runtime.gpu_filter_path.length > 0,
    "resolved CUDA wrapper path is missing");
  check(final.gpu_backend === "cuda", "final telemetry backend is not CUDA");
  check(final.gpu_pipeline === leg.expectedActivePipeline,
    `active GPU pipeline is ${final.gpu_pipeline}, expected ${leg.expectedActivePipeline}`);
  check(parsed.planEnd?.gpu_stage_a_enabled === leg.expectGpuStageA,
    `gpu_stage_a_enabled is ${parsed.planEnd?.gpu_stage_a_enabled}, expected ${leg.expectGpuStageA}`);
  check(exactInteger(final, "processed") === expectedCount, "processed count does not match requested count");
  check(exactInteger(final, "logical_seeds_requested") === expectedCount,
    "logical_seeds_requested does not match requested count");
  check(exactInteger(final, "physical_seeds_checked") === expectedCount,
    "physical_seeds_checked does not match requested count");
  check(exactInteger(final, "sampled_skipped_seeds") === 0n, "sampled seeds were skipped");
  check(exactInteger(final, "placement_sample_stride", "1") === 1n, "placement sample stride is not 1");
  for (const field of SEED_LOSS_COUNTER_FIELDS) {
    check(exactInteger(final, field) === 0n, `${field} is nonzero`);
  }
  check(final.lossless_ok === true, "lossless_ok is not true");
  check(final.done === true, "final progress is not marked done");
  check(final.mc_version_token === "26.1.2", `mc_version_token is ${final.mc_version_token}`);
  check(final.java_vanilla_validation === false, "Java structure validation unexpectedly enabled");
  check(seedSet.duplicateCount === 0, "saved seed output contains duplicates");
  check(exactInteger(final, "cpu_hits") === BigInt(seedSet.uniqueCount),
    "saved unique seed count does not equal final cpu_hits");

  const wrapperPath = parsed.runtime.gpu_filter_path;
  const wrapperHash = typeof wrapperPath === "string" && fs.existsSync(wrapperPath)
    ? sha256File(wrapperPath)
    : null;
  return {
    id: leg.id,
    stage_a_mode: leg.stageAMode,
    requested_pipeline: leg.pipeline,
    status: assertions.length === 0 ? "ok" : "invalid",
    assertion_failures: assertions,
    wall_seconds: Number(wallSeconds.toFixed(6)),
    scanner_elapsed_seconds: parsed.elapsedSeconds,
    scanner_throughput_seeds_per_second: parsed.throughputSeedsPerSecond,
    runtime: parsed.runtime,
    runtime_cuda_wrapper_sha256: wrapperHash,
    telemetry: telemetrySnapshot(final),
    plan_start: parsed.planStart,
    plan_end: parsed.planEnd,
    seed_set: {
      raw_count: String(seedSet.rawCount),
      unique_count: String(seedSet.uniqueCount),
      duplicate_count: String(seedSet.duplicateCount),
      sorted_sha256: seedSet.hash,
      raw_file: relativeTo(runDirectory, seedSet.rawFile),
      sorted_file: relativeTo(runDirectory, seedSet.sortedFile),
      duplicates_file: relativeTo(runDirectory, seedSet.duplicatesFile),
    },
    files: {
      stdout: relativeTo(runDirectory, stdoutFile),
      stderr: relativeTo(runDirectory, stderrFile),
      command: relativeTo(runDirectory, path.join(legDirectory, "command.json")),
    },
    _seedSet: seedSet,
  };
}

function compareSeedSets(referenceLeg, candidateLeg, runDirectory) {
  const comparisonDirectory = path.join(runDirectory, "comparisons");
  fs.mkdirSync(comparisonDirectory, { recursive: true });
  const id = `${candidateLeg.id}-vs-${referenceLeg.id}`;
  const missing = [];
  const extra = [];
  const reference = referenceLeg._seedSet.sorted;
  const candidate = candidateLeg._seedSet.sorted;
  let left = 0;
  let right = 0;
  while (left < reference.length || right < candidate.length) {
    if (left >= reference.length) {
      extra.push(candidate[right++]);
    } else if (right >= candidate.length) {
      missing.push(reference[left++]);
    } else if (reference[left] === candidate[right]) {
      left += 1;
      right += 1;
    } else if (reference[left] < candidate[right]) {
      missing.push(reference[left++]);
    } else {
      extra.push(candidate[right++]);
    }
  }
  const missingFile = path.join(comparisonDirectory, `${id}.missing.txt`);
  const extraFile = path.join(comparisonDirectory, `${id}.extra.txt`);
  fs.writeFileSync(missingFile, missing.length > 0 ? `${missing.join("\n")}\n` : "", "utf8");
  fs.writeFileSync(extraFile, extra.length > 0 ? `${extra.join("\n")}\n` : "", "utf8");
  return {
    id,
    status: missing.length === 0 && extra.length === 0 ? "match" : "mismatch",
    reference_unique_count: String(reference.length),
    candidate_unique_count: String(candidate.length),
    reference_sorted_sha256: referenceLeg._seedSet.hash,
    candidate_sorted_sha256: candidateLeg._seedSet.hash,
    missing_count: String(missing.length),
    extra_count: String(extra.length),
    missing_preview: missing.slice(0, 20).map(String),
    extra_preview: extra.slice(0, 20).map(String),
    missing_file: relativeTo(runDirectory, missingFile),
    extra_file: relativeTo(runDirectory, extraFile),
  };
}

function addCandidateMetrics(leg, referenceLeg, requestedCount) {
  const gpuCandidates = exactInteger(leg.telemetry, "gpu_total_hits");
  const physical = exactInteger(leg.telemetry, "physical_seeds_checked", requestedCount);
  const referenceFinal = BigInt(referenceLeg.seed_set.unique_count);
  const excess = gpuCandidates - referenceFinal;
  leg.candidate_metrics = {
    gpu_candidates: gpuCandidates.toString(),
    reference_final_hits: referenceFinal.toString(),
    candidate_excess_over_reference: excess.toString(),
    candidate_inflation: decimalRatio(gpuCandidates, referenceFinal),
    gpu_hit_rate: decimalRatio(gpuCandidates, physical),
    gpu_rejection_rate: decimalRatio(physical - gpuCandidates, physical),
  };
}

function tryCommand(command, args) {
  const result = spawnSync(command, args, { encoding: "utf8", windowsHide: true, timeout: 5000 });
  return result.status === 0 ? String(result.stdout).trim() : null;
}

function serializableLeg(leg) {
  const { _seedSet, ...serializable } = leg;
  return serializable;
}

function runSelfTest() {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "helixseed-cuda-compare-selftest-"));
  try {
    const raw = path.join(temp, "raw.txt");
    fs.writeFileSync(raw, "9007199254740993\n2\n-9223372036854775808\n2\n", "utf8");
    const set = loadSeedSet(raw, temp);
    const expected = ["-9223372036854775808", "2", "9007199254740993"];
    if (set.sorted.map(String).join(",") !== expected.join(",")) {
      throw new Error("64-bit signed seed sorting failed");
    }
    if (set.duplicateCount !== 1 || set.rawCount !== 4 || set.uniqueCount !== 3) {
      throw new Error("seed duplicate accounting failed");
    }
    if (set.hash !== sha256Seeds(expected.map(BigInt))) {
      throw new Error("canonical seed hashing failed");
    }
    const exact = parseJsonPreservingIntegers('{"count":9007199254740993,"seconds":1.25,"done":true}');
    if (exact.count !== "9007199254740993" || exact.seconds !== 1.25 || exact.done !== true) {
      throw new Error("integer-preserving telemetry parser failed");
    }
    const normalized = normalizeQuery({ performance: { candidate_cap_mode: "adaptive" } }, "0");
    if (normalized.performance.candidate_cap_mode !== "none" ||
        normalized.performance.strict_surrogate !== "off" ||
        normalized.safety.completeness !== "approximate") {
      throw new Error("lossless query normalization failed");
    }
    if (parseQueryJson('\uFEFF{"version":1}').version !== 1) {
      throw new Error("UTF-8 BOM query parsing failed");
    }
    if (decimalRatio(10n, 4n) !== "2.500000") {
      throw new Error("candidate ratio formatting failed");
    }
    console.log("[ok] compare_cuda_cpu self-test passed");
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
}

function main() {
  const options = parseArgs(process.argv.slice(2));
  if (options.help) {
    console.log(usage());
    return;
  }
  if (options.selfTest) {
    runSelfTest();
    return;
  }
  validateOptions(options);

  const queryName = safeName(path.basename(options.query, path.extname(options.query)));
  const runName = safeName(options.runName ?? `${queryName}-${timestamp()}-${process.pid}`);
  const runDirectory = createUniqueRunDirectory(options.output, runName);
  const originalQueryText = fs.readFileSync(options.query, "utf8");
  const originalQuery = parseQueryJson(originalQueryText);
  const normalizedQuery = normalizeQuery(originalQuery, options.strictWorkers);
  const originalQueryFile = path.join(runDirectory, "query.original.json");
  const normalizedQueryFile = path.join(runDirectory, "query.normalized.json");
  fs.writeFileSync(originalQueryFile, originalQueryText, "utf8");
  fs.writeFileSync(normalizedQueryFile, `${JSON.stringify(normalizedQuery, null, 2)}\n`, "utf8");

  const summary = {
    schema_version: 1,
    status: "running",
    generated_at: new Date().toISOString(),
    run_directory: runDirectory,
    invocation: {
      query: options.query,
      start: options.start,
      count: options.count,
      output_root: options.output,
      batch_size: options.batchSize,
      strict_workers: options.strictWorkers,
      upper16: options.upper16,
      output_mode: options.outputMode,
      mc_version: "26.1.2",
      completeness: "approximate-lossless",
      java_structure_validation: "off",
    },
    build: {
      scanner: options.scanner,
      scanner_sha256: sha256File(options.scanner),
      original_query_sha256: sha256File(originalQueryFile),
      normalized_query_sha256: sha256File(normalizedQueryFile),
      git_head: tryCommand("git", ["-C", repoRoot, "rev-parse", "HEAD"]),
      node: process.version,
      platform: process.platform,
      arch: process.arch,
      hostname: os.hostname(),
      cpus: os.cpus().length,
      nvidia_smi: tryCommand("nvidia-smi", [
        "--query-gpu=name,driver_version,pci.bus_id",
        "--format=csv,noheader",
      ]),
    },
    query_files: {
      original: relativeTo(runDirectory, originalQueryFile),
      normalized: relativeTo(runDirectory, normalizedQueryFile),
    },
    legs: {},
    comparisons: {},
  };
  const summaryFile = path.join(runDirectory, "summary.json");
  const legs = [
    {
      id: "cpu-gpu-off",
      stageAMode: "gpu-off",
      pipeline: "sync",
      expectedActivePipeline: "off",
      expectGpuStageA: false,
    },
    {
      id: "cuda-sync",
      stageAMode: "multi",
      pipeline: "sync",
      expectedActivePipeline: "sync",
      expectGpuStageA: true,
    },
    {
      id: "cuda-async",
      stageAMode: "multi",
      pipeline: "async",
      expectedActivePipeline: "async",
      expectGpuStageA: true,
    },
  ];

  try {
    const results = [];
    for (const leg of legs) {
      console.log(`[run] ${leg.id} start=${options.start} count=${options.count} batch=${options.batchSize}`);
      const result = runLeg({ leg, normalizedQueryFile, options, runDirectory });
      results.push(result);
      summary.legs[leg.id] = serializableLeg(result);
      console.log(
        `[done] ${leg.id} status=${result.status} wall=${result.wall_seconds}s ` +
        `hits=${result.seed_set.unique_count} hash=${result.seed_set.sorted_sha256.slice(0, 12)}`,
      );
      fs.writeFileSync(summaryFile, `${JSON.stringify(summary, null, 2)}\n`, "utf8");
    }

    const [cpu, sync, async] = results;
    addCandidateMetrics(sync, cpu, options.count);
    addCandidateMetrics(async, cpu, options.count);
    summary.legs[sync.id] = serializableLeg(sync);
    summary.legs[async.id] = serializableLeg(async);
    const comparisons = [
      compareSeedSets(cpu, sync, runDirectory),
      compareSeedSets(cpu, async, runDirectory),
      compareSeedSets(sync, async, runDirectory),
    ];
    for (const comparison of comparisons) {
      summary.comparisons[comparison.id] = comparison;
    }
    const invalidLegs = results.filter((leg) => leg.status !== "ok");
    const mismatches = comparisons.filter((comparison) => comparison.status !== "match");
    summary.status = invalidLegs.length === 0 && mismatches.length === 0 ? "pass" : "fail";
    summary.completed_at = new Date().toISOString();
    summary.failures = [
      ...invalidLegs.map((leg) => `${leg.id}: ${leg.assertion_failures.join("; ")}`),
      ...mismatches.map((comparison) =>
        `${comparison.id}: missing=${comparison.missing_count}, extra=${comparison.extra_count}`),
    ];
    fs.writeFileSync(summaryFile, `${JSON.stringify(summary, null, 2)}\n`, "utf8");
    console.log(`[${summary.status}] summary ${summaryFile}`);
    if (summary.status !== "pass") {
      process.exitCode = 1;
    }
  } catch (error) {
    summary.status = "error";
    summary.completed_at = new Date().toISOString();
    summary.error = error instanceof Error ? error.stack ?? error.message : String(error);
    fs.writeFileSync(summaryFile, `${JSON.stringify(summary, null, 2)}\n`, "utf8");
    console.error(`[error] ${error instanceof Error ? error.message : String(error)}`);
    console.error(`[error] partial summary ${summaryFile}`);
    process.exitCode = 1;
  }
}

try {
  main();
} catch (error) {
  console.error(`[error] ${error instanceof Error ? error.message : String(error)}`);
  console.error(usage());
  process.exitCode = 1;
}
