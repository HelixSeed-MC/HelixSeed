import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const decompiledRoot =
  process.env.MINECRAFT_DECOMPILED_26_2 ??
  "C:\\Users\\David\\Desktop\\Minecraft-Decompiled-26.2";
const fixtureRoot = path.join(decompiledRoot, "resources", "data", "minecraft", "worldgen", "structure_set");

function readJson(fileName) {
  return JSON.parse(fs.readFileSync(path.join(fixtureRoot, fileName), "utf8"));
}

function assertEq(actual, expected, label) {
  if (actual !== expected) {
    throw new Error(`${label}: expected ${expected}, got ${actual}`);
  }
}

function assertApprox(actual, expected, label) {
  if (Math.abs(Number(actual) - expected) > 1e-9) {
    throw new Error(`${label}: expected ${expected}, got ${actual}`);
  }
}

function placementOf(fileName) {
  const json = readJson(fileName);
  if (!json.placement || json.placement.type !== "minecraft:random_spread") {
    throw new Error(`${fileName}: expected minecraft:random_spread placement`);
  }
  return json.placement;
}

const village = placementOf("villages.json");
assertEq(village.spacing, 34, "villages spacing");
assertEq(village.separation, 8, "villages separation");
assertEq(village.salt, 10387312, "villages salt");

const portals = placementOf("ruined_portals.json");
assertEq(portals.spacing, 40, "ruined portals spacing");
assertEq(portals.separation, 15, "ruined portals separation");
assertEq(portals.salt, 34222645, "ruined portals salt");

const outpost = placementOf("pillager_outposts.json");
assertEq(outpost.spacing, 32, "outpost spacing");
assertEq(outpost.separation, 8, "outpost separation");
assertEq(outpost.salt, 165745296, "outpost salt");
assertApprox(outpost.frequency, 0.2, "outpost frequency");
assertEq(outpost.frequency_reduction_method, "legacy_type_1", "outpost frequency reduction");
assertEq(outpost.exclusion_zone?.chunk_count, 10, "outpost exclusion chunk count");
assertEq(outpost.exclusion_zone?.other_set, "minecraft:villages", "outpost exclusion set");

const nativeSource = fs.readFileSync(path.join(repoRoot, "native", "scanner_native.cpp"), "utf8");
if (!nativeSource.includes('{"pillager_outpost", {32, 8, 165745296, SCAN_SPREAD_PILLAGER_OUTPOST}}')) {
  throw new Error("native pillager_outpost preset must use SCAN_SPREAD_PILLAGER_OUTPOST");
}

console.log("26.2 fixture checks passed");
