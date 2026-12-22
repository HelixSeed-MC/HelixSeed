import { enableUpdates } from "./updates";
import { enableAreas } from "./area";
import lootTables from "../shared/loot-items.json";
import "./styles.css";
import {
  Activity,
  BookOpen,
  ArrowUpDown,
  Blocks,
  Camera,
  Copy,
  Cpu,
  createIcons,
  Download,
  FolderOpen,
  Gauge,
  Info,
  ListChecks,
  Map as MapIcon,
  PackageCheck,
  Pause,
  Play,
  Plus,
  Radar,
  Route,
  Settings as SettingsIcon,
  Square,
  Star,
  Terminal,
  Trash2,
  X
} from "lucide";
import type { AppContext, ScannerProgress, SeedTarget } from "../shared/contracts";
import type { HelixSeedApi } from "../preload/preload";
import { LineChart } from "./telemetry/chart";
import { TelemetryStore, type SeriesDefinition, type TelemetrySnapshot } from "./telemetry/store";

type DimensionName = "overworld" | "nether" | "end";

type ConstraintRow = {
  rules?: RuleDraft[];
  cover?: "surface" | "cave";
  targetY?: number;
  levelIndex?: number;
  levelTolerance?: number;
  id: string;
  structure: string;
  dimension: DimensionName;
  anchor: string;
  radius: string;
  mode: "strict" | "placement" | "mixed";
  structureSettings?: ConstraintStructureSettings;
};

type ConstraintStructureSettings = Record<string, string[]>;

type StructureSettingOption = {
  id: string;
  label: string;
  enforcedStructure?: string;
  disabled?: boolean;
  note?: string;
};

type StructureSettingGroup = {
  id: string;
  label: string;
  options: StructureSettingOption[];
};

type StructureSettingDefinition = {
  family: string;
  title: string;
  groups: StructureSettingGroup[];
};

type BiomeRow = {
  point: string;
  dimension: DimensionName;
  y: string;
  radius: string;
  allowed: string;
};

type LootRow = {
  constraint: string;
  source: string;
  required: string;
};

type QueryConstraint = {
  point_rules?: PointRule[];
  terrain_cover?: ConstraintRow["cover"];
  target_y?: number;
  level_with?: string;
  level_tolerance?: number;
  id: string;
  structure: string;
  dimension: string;
  mode: string;
  within: {
    anchor: string;
    radius: number;
  };
  required: boolean;
  track_found: boolean;
  structure_settings?: ConstraintStructureSettings;
};

type ControlOp =
  | { op: "skip_if"; mask: number; expected: number }
  | { op: "stop_if"; mask: number; expected: number }
  | { op: "require_if"; mask: number; expected: number; also_id: string };

type SeedResult = {
  world: string;
  id: string;
  display: string;
  copy: string;
  detail?: string;
  stage?: "placement" | "strict";
};

type Settings = {
  scanMode: "placement" | "strict" | "mixed";
  mcVersion: string;
  start: string;
  count: string;
  batchSize: string;
  maxPrint: string;
  progressInterval: string;
  outputMode: "raw" | "lift64" | "both" | "world64";
  upper16: string;
  javaValidation: "auto" | "off" | "strict";
  safetyCompleteness: "exact" | "approximate";
  defaultAnchor: "origin" | "spawn";
  printClosest: boolean;
  terminalMode: boolean;
  executionMode: "auto" | "scalar" | "simd-x4" | "simd-x8" | "max-throughput";
  stageAMode: "auto" | "single" | "multi" | "cpu-a5" | "gpu-off";
  gpuPipeline: "auto" | "async" | "sync";
  gpuBackend: "auto" | "cuda" | "opencl";
  gpuInflightBatches: "auto" | "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8";
  strictSurrogate: "off" | "balanced" | "aggressive" | "ultra" | "turbo" | "lightspeed";
  strictWorkers: string;
  mixedQueueCapacity: string;
  mixedSurvivorCap: string;
  mixedAdaptiveThrottling: boolean;
  saveTxt: string;
  candidateCapMode: "adaptive" | "fixed" | "none";
  fixedCap: string;
};

type State = {
  context: AppContext | null;
  running: boolean;
  paused: boolean;
  activeScanMode: Settings["scanMode"];
  resultStageFilter: "all" | "placement" | "strict";
  activeConstraintSettingsIndex: number | null;
  settings: Settings;
  constraints: ConstraintRow[];
  biomes: BiomeRow[];
  loot: LootRow[];
  foundSeeds: SeedResult[];
};

type ScanOverrides = Partial<Pick<
  Settings,
  | "start"
  | "count"
  | "batchSize"
  | "maxPrint"
  | "progressInterval"
  | "outputMode"
  | "upper16"
  | "javaValidation"
  | "safetyCompleteness"
  | "printClosest"
  | "terminalMode"
  | "scanMode"
  | "executionMode"
  | "stageAMode"
  | "gpuPipeline"
  | "gpuBackend"
  | "gpuInflightBatches"
  | "strictWorkers"
  | "mixedQueueCapacity"
  | "mixedSurvivorCap"
  | "mixedAdaptiveThrottling"
  | "saveTxt"
>>;

type QueryObject = {
  version: 1;
  logic: string;
  anchor: { type: string };
  constraints: QueryConstraint[];
  biome_filters: Array<{ point: string; dimension: string; y: number; radius: number; allowed: string[] }>;
  loot_filters: Array<{ constraint: string; structure: string; required: Record<string, number> }>;
  control_ops: ControlOp[];
  output: { detail: string };
  safety: { completeness: string };
  performance: {
    strict_workers: number;
    execution_mode: string;
    compiled_stage_a_mode: string;
    candidate_cap_mode: string;
    strict_surrogate: string;
    fixed_cap: number;
  };
};

type CompiledScan = {
  query: QueryObject;
  scan: ScanOverrides;
};

function queryNeedsLosslessPerformance(
  constraints: Array<{ mode?: string; within?: { anchor?: string }; structure_settings?: ConstraintStructureSettings }>,
  biomeFilters: unknown[],
  lootFilters: unknown[],
  sculptEnabled = false,
  completeness: Settings["safetyCompleteness"] = "exact"
): boolean {
  if (lootFilters.length > 0) {
    return true;
  }
  if (completeness !== "exact") {
    return false;
  }
  if (biomeFilters.length > 0 || sculptEnabled) {
    return true;
  }
  return constraints.some((constraint) => {
    const mode = String(constraint.mode ?? "strict");
    const anchor = String(constraint.within?.anchor ?? "");
    return mode === "strict" ||
      mode === "mixed" ||
      anchor.startsWith("constraint:") ||
      Object.keys(constraint.structure_settings ?? {}).length > 0;
  });
}

const dimensions: DimensionName[] = ["overworld", "nether", "end"];

type StructureOption = {
  id: string;
  canonical: string;
  dimension: DimensionName;
  strictOnly?: boolean;
};

const structureOptions: StructureOption[] = [
  { id: "village", canonical: "village", dimension: "overworld" },
  { id: "village_plains", canonical: "village", dimension: "overworld", strictOnly: true },
  { id: "village_desert", canonical: "village", dimension: "overworld", strictOnly: true },
  { id: "village_savanna", canonical: "village", dimension: "overworld", strictOnly: true },
  { id: "village_snowy", canonical: "village", dimension: "overworld", strictOnly: true },
  { id: "village_taiga", canonical: "village", dimension: "overworld", strictOnly: true },
  { id: "plains_village", canonical: "village", dimension: "overworld", strictOnly: true },
  { id: "desert_village", canonical: "village", dimension: "overworld", strictOnly: true },
  { id: "savanna_village", canonical: "village", dimension: "overworld", strictOnly: true },
  { id: "snowy_village", canonical: "village", dimension: "overworld", strictOnly: true },
  { id: "taiga_village", canonical: "village", dimension: "overworld", strictOnly: true },
  { id: "abandoned_camp", canonical: "abandoned_camp", dimension: "overworld" },
  { id: "nether_complex", canonical: "nether_complex", dimension: "nether" },
  { id: "desert_pyramid", canonical: "desert_pyramid", dimension: "overworld" },
  { id: "desert_temple", canonical: "desert_pyramid", dimension: "overworld" },
  { id: "igloo", canonical: "igloo", dimension: "overworld" },
  { id: "jungle_temple", canonical: "jungle_temple", dimension: "overworld" },
  { id: "jungle_pyramid", canonical: "jungle_temple", dimension: "overworld" },
  { id: "swamp_hut", canonical: "swamp_hut", dimension: "overworld" },
  { id: "witch_hut", canonical: "swamp_hut", dimension: "overworld" },
  { id: "ocean_ruin", canonical: "ocean_ruin", dimension: "overworld" },
  { id: "ocean_ruin_cold", canonical: "ocean_ruin", dimension: "overworld" },
  { id: "ocean_ruin_warm", canonical: "ocean_ruin", dimension: "overworld" },
  { id: "underwater_ruin", canonical: "ocean_ruin", dimension: "overworld" },
  { id: "shipwreck", canonical: "shipwreck", dimension: "overworld" },
  { id: "shipwreck_beached", canonical: "shipwreck", dimension: "overworld" },
  { id: "beached_shipwreck", canonical: "shipwreck", dimension: "overworld" },
  { id: "ruined_portal", canonical: "ruined_portal", dimension: "overworld" },
  { id: "ruined_portal_desert", canonical: "ruined_portal", dimension: "overworld" },
  { id: "ruined_portal_jungle", canonical: "ruined_portal", dimension: "overworld" },
  { id: "ruined_portal_mountain", canonical: "ruined_portal", dimension: "overworld" },
  { id: "ruined_portal_ocean", canonical: "ruined_portal", dimension: "overworld" },
  { id: "ruined_portal_swamp", canonical: "ruined_portal", dimension: "overworld" },
  { id: "ocean_monument", canonical: "ocean_monument", dimension: "overworld" },
  { id: "monument", canonical: "ocean_monument", dimension: "overworld" },
  { id: "woodland_mansion", canonical: "woodland_mansion", dimension: "overworld" },
  { id: "mansion", canonical: "woodland_mansion", dimension: "overworld" },
  { id: "trial_chambers", canonical: "trial_chambers", dimension: "overworld" },
  { id: "trial_chamber", canonical: "trial_chambers", dimension: "overworld" },
  { id: "pillager_outpost", canonical: "pillager_outpost", dimension: "overworld" },
  { id: "outpost", canonical: "pillager_outpost", dimension: "overworld" },
  { id: "buried_treasure", canonical: "buried_treasure", dimension: "overworld" },
  { id: "treasure", canonical: "buried_treasure", dimension: "overworld" },
  { id: "ancient_city", canonical: "ancient_city", dimension: "overworld" },
  { id: "trail_ruin", canonical: "trail_ruin", dimension: "overworld" },
  { id: "trail_ruins", canonical: "trail_ruin", dimension: "overworld" },
  { id: "mineshaft", canonical: "mineshaft", dimension: "overworld" },
  { id: "abandoned_mineshaft", canonical: "mineshaft", dimension: "overworld" },
  { id: "mineshaft_mesa", canonical: "mineshaft", dimension: "overworld" },
  { id: "mesa_mineshaft", canonical: "mineshaft", dimension: "overworld" },
  { id: "badlands_mineshaft", canonical: "mineshaft", dimension: "overworld" },
  { id: "desert_well", canonical: "desert_well", dimension: "overworld" },
  { id: "geode", canonical: "geode", dimension: "overworld" },
  { id: "stronghold", canonical: "stronghold", dimension: "overworld" },
  { id: "quad_hut", canonical: "swamp_hut", dimension: "overworld", strictOnly: true },
  { id: "quad_swamp_hut", canonical: "swamp_hut", dimension: "overworld", strictOnly: true },
  { id: "quad_witch_hut", canonical: "swamp_hut", dimension: "overworld", strictOnly: true },
  { id: "quad_monument", canonical: "ocean_monument", dimension: "overworld", strictOnly: true },
  { id: "quad_ocean_monument", canonical: "ocean_monument", dimension: "overworld", strictOnly: true },
  { id: "quad_desert_pyramid", canonical: "desert_pyramid", dimension: "overworld", strictOnly: true },
  { id: "quad_desert_temple", canonical: "desert_pyramid", dimension: "overworld", strictOnly: true },
  { id: "quad_igloo", canonical: "igloo", dimension: "overworld", strictOnly: true },
  { id: "quad_jungle_temple", canonical: "jungle_temple", dimension: "overworld", strictOnly: true },
  { id: "quad_jungle_pyramid", canonical: "jungle_temple", dimension: "overworld", strictOnly: true },
  { id: "fortress", canonical: "fortress", dimension: "nether" },
  { id: "nether_fortress", canonical: "fortress", dimension: "nether" },
  { id: "bastion_remnant", canonical: "bastion_remnant", dimension: "nether" },
  { id: "bastion", canonical: "bastion_remnant", dimension: "nether" },
  { id: "nether_fossil", canonical: "nether_fossil", dimension: "nether" },
  { id: "ruined_portal_nether", canonical: "ruined_portal_nether", dimension: "nether" },
  { id: "nether_ruined_portal", canonical: "ruined_portal_nether", dimension: "nether" },
  { id: "end_city", canonical: "end_city", dimension: "end" }
];

function availableStructureOptions(): StructureOption[] {
  if (supportsModernPlacement(state.settings.mcVersion.trim())) {
    // Wells and geodes are placed features, outside the structure registry.
    const unavailable = ["desert_well", "geode"];
    if (!["26.3","26.4","26.4.1"].includes(state.settings.mcVersion.trim())) unavailable.push("abandoned_camp");
    return structureOptions.filter(option => option.id === option.canonical && !option.strictOnly && !unavailable.includes(option.id));
  }
  return structureOptions.filter(option => option.id !== "abandoned_camp" && option.id !== "nether_complex");
}
const structureOptionById = new Map(structureOptions.map((option) => [option.id, option]));

const structureSettingDefinitions: Record<string, StructureSettingDefinition> = {
  stronghold: {
    family: "stronghold",
    title: "Stronghold settings",
    groups: [
      {
        id: "eyes",
        label: "Eyes of Ender in the portal · select any accepted counts",
        options: Array.from({ length: 13 }, (_, n) => ({ id: String(n), label: n + "/12 eyes" }))
      },
      {
        id: "libraries",
        label: "Libraries",
        options: [0, 1, 2].map(n => ({ id: String(n), label: n === 1 ? "1 library" : n + " libraries" }))
      }
    ]
  },
  village: {
    family: "village",
    title: "Village settings",
    groups: [
      {
        id: "style",
        label: "Biome style",
        options: [
          { id: "plains", label: "Plains", enforcedStructure: "village_plains" },
          { id: "desert", label: "Desert", enforcedStructure: "village_desert" },
          { id: "savanna", label: "Savanna", enforcedStructure: "village_savanna" },
          { id: "snowy", label: "Snowy", enforcedStructure: "village_snowy" },
          { id: "taiga", label: "Taiga", enforcedStructure: "village_taiga" }
        ]
      },
      {
        id: "state",
        label: "State",
        options: [
          { id: "abandoned", label: "Abandoned" }
        ]
      },
      {
        id: "buildings",
        label: "Buildings",
        options: [
          { id: "village_armorer", label: "Armorer" },
          { id: "village_butcher", label: "Butcher" },
          { id: "village_cartographer", label: "Cartographer" },
          { id: "village_fisher", label: "Fisher" },
          { id: "village_fletcher", label: "Fletcher" },
          { id: "village_mason", label: "Mason" },
          { id: "village_shepherd", label: "Shepherd" },
          { id: "village_tannery", label: "Tannery" },
          { id: "village_temple", label: "Temple" },
          { id: "village_toolsmith", label: "Toolsmith" },
          { id: "village_weaponsmith", label: "Blacksmith / weaponsmith" }
        ]
      }
    ]
  },
  ruined_portal: {
    family: "ruined_portal",
    title: "Ruined portal settings",
    groups: [
      {
        id: "type",
        label: "Type",
        options: [
          { id: "desert", label: "Desert", disabled: true, note: "variant validation not wired yet" },
          { id: "jungle", label: "Jungle", disabled: true, note: "variant validation not wired yet" },
          { id: "mountain", label: "Mountain", disabled: true, note: "variant validation not wired yet" },
          { id: "ocean", label: "Ocean", disabled: true, note: "variant validation not wired yet" },
          { id: "swamp", label: "Swamp", disabled: true, note: "variant validation not wired yet" },
          { id: "nether", label: "Nether", disabled: true, note: "variant validation not wired yet" }
        ]
      }
    ]
  },
  shipwreck: {
    family: "shipwreck",
    title: "Shipwreck settings",
    groups: [
      {
        id: "type",
        label: "Type",
        options: [
          { id: "ocean", label: "Ocean", disabled: true, note: "variant validation not wired yet" },
          { id: "beached", label: "Beached", disabled: true, note: "variant validation not wired yet" }
        ]
      }
    ]
  },
  ocean_ruin: {
    family: "ocean_ruin",
    title: "Ocean ruin settings",
    groups: [
      {
        id: "temperature",
        label: "Temperature",
        options: [
          { id: "cold", label: "Cold", disabled: true, note: "variant validation not wired yet" },
          { id: "warm", label: "Warm", disabled: true, note: "variant validation not wired yet" }
        ]
      },
      {
        id: "size",
        label: "Size",
        options: [
          { id: "big", label: "Big", disabled: true, note: "variant validation not wired yet" },
          { id: "small", label: "Small", disabled: true, note: "variant validation not wired yet" }
        ]
      }
    ]
  },
  mineshaft: {
    family: "mineshaft",
    title: "Mineshaft settings",
    groups: [
      {
        id: "type",
        label: "Type",
        options: [
          { id: "standard", label: "Standard", disabled: true, note: "variant validation not wired yet" },
          { id: "badlands", label: "Badlands / mesa", disabled: true, note: "variant validation not wired yet" }
        ]
      }
    ]
  },
  bastion_remnant: {
    family: "bastion_remnant",
    title: "Bastion settings",
    groups: [
      {
        id: "type",
        label: "Type",
        options: [
          { id: "bridge", label: "Bridge", disabled: true, note: "variant validation not wired yet" },
          { id: "hoglin_stable", label: "Hoglin stable", disabled: true, note: "variant validation not wired yet" },
          { id: "housing", label: "Housing", disabled: true, note: "variant validation not wired yet" },
          { id: "treasure", label: "Treasure", disabled: true, note: "variant validation not wired yet" }
        ]
      }
    ]
  },
  trial_chambers: {
    family: "trial_chambers",
    title: "Trial chambers settings",
    groups: [
      {
        id: "vaults",
        label: "Vaults",
        options: [
          { id: "reward_common", label: "Common reward", disabled: true, note: "vault validation not wired yet" },
          { id: "reward_rare", label: "Rare reward", disabled: true, note: "vault validation not wired yet" },
          { id: "reward_unique", label: "Unique reward", disabled: true, note: "vault validation not wired yet" },
          { id: "ominous_common", label: "Ominous common", disabled: true, note: "vault validation not wired yet" },
          { id: "ominous_rare", label: "Ominous rare", disabled: true, note: "vault validation not wired yet" },
          { id: "ominous_unique", label: "Ominous unique", disabled: true, note: "vault validation not wired yet" }
        ]
      }
    ]
  }
};

const exactLootSources = [
  "ruined_portal_nether",
  "buried_treasure",
  "blacksmith",
  "ruined_portal",
  "village_weaponsmith"
];

const lootSourceAliases: Record<string, string> = {
  blacksmith: "village_weaponsmith",
  weaponsmith: "village_weaponsmith",
  village_blacksmith: "village_weaponsmith"
};

const lootSourceFamilies: Record<string, string> = {
  abandoned_mineshaft: "mineshaft",
  ancient_city: "ancient_city",
  ancient_city_ice_box: "ancient_city",
  bastion_bridge: "bastion_remnant",
  bastion_hoglin_stable: "bastion_remnant",
  bastion_other: "bastion_remnant",
  bastion_treasure: "bastion_remnant",
  buried_treasure: "buried_treasure",
  desert_pyramid: "desert_pyramid",
  end_city_treasure: "end_city",
  igloo_chest: "igloo",
  jungle_temple: "jungle_temple",
  jungle_temple_dispenser: "jungle_temple",
  nether_bridge: "fortress",
  pillager_outpost: "pillager_outpost",
  ruined_portal: "ruined_portal",
  ruined_portal_nether: "ruined_portal",
  shipwreck_map: "shipwreck",
  shipwreck_supply: "shipwreck",
  shipwreck_treasure: "shipwreck",
  stronghold_corridor: "stronghold",
  stronghold_crossing: "stronghold",
  stronghold_library: "stronghold",
  trial_chambers_corridor: "trial_chambers",
  trial_chambers_entrance: "trial_chambers",
  trial_chambers_intersection: "trial_chambers",
  trial_chambers_intersection_barrel: "trial_chambers",
  trial_chambers_reward: "trial_chambers",
  trial_chambers_reward_common: "trial_chambers",
  trial_chambers_reward_ominous: "trial_chambers",
  trial_chambers_reward_ominous_common: "trial_chambers",
  trial_chambers_reward_ominous_rare: "trial_chambers",
  trial_chambers_reward_ominous_unique: "trial_chambers",
  trial_chambers_reward_rare: "trial_chambers",
  trial_chambers_reward_unique: "trial_chambers",
  trial_chambers_supply: "trial_chambers",
  underwater_ruin_big: "ocean_ruin",
  underwater_ruin_small: "ocean_ruin",
  blacksmith: "village",
  village_armorer: "village",
  village_butcher: "village",
  village_cartographer: "village",
  village_desert_house: "village",
  village_fisher: "village",
  village_fletcher: "village",
  village_mason: "village",
  village_plains_house: "village",
  village_savanna_house: "village",
  village_shepherd: "village",
  village_snowy_house: "village",
  village_taiga_house: "village",
  village_tannery: "village",
  village_temple: "village",
  village_toolsmith: "village",
  village_weaponsmith: "village",
  woodland_mansion: "woodland_mansion"
};

function normalizeDimensionName(value: string | undefined, fallback: DimensionName = "overworld"): DimensionName {
  const normalized = normalizeName(value ?? "");
  if (!normalized) return fallback;
  if (normalized === "nether" || normalized === "the_nether" || normalized === "hell") return "nether";
  if (normalized === "end" || normalized === "the_end") return "end";
  return "overworld";
}

function structureOptionFor(structure: string): StructureOption | undefined {
  return structureOptionById.get(normalizeName(structure));
}

function canonicalStructureName(structure: string): string {
  return structureOptionFor(structure)?.canonical ?? normalizeName(structure);
}

function canonicalLootSourceName(source: string): string {
  const normalized = normalizeName(source);
  return lootSourceAliases[normalized] ?? canonicalStructureName(normalized);
}

function defaultDimensionForStructure(structure: string): DimensionName {
  return structureOptionFor(structure)?.dimension ?? "overworld";
}

function modernStructureNeedsMixed(structure: string): boolean {
  return ["bastion_remnant", "fortress", "stronghold"].includes(canonicalStructureName(structure));
}

// Advanced rules stay on their structure. References use row indices until
// compilation so renaming an ID does not change a relationship.
let advanced = localStorage.getItem("advanced") === "on";
const directions = ["North","Northeast","East","Southeast","South","Southwest","West","Northwest"];
const metrics = {
  horizontal: ["Horizontal distance", "Straight-line distance across X and Z.", "", "128"],
  spatial: ["3D distance", "Includes the vertical gap. Useful for stacked structures.", "", "64"],
  taxicab: ["Grid route", "Blocks travelled along X then Z, ignoring terrain.", "", "128"],
  portal: ["Nether travel", "Horizontal gap in Overworld blocks after multiplying Nether X/Z by 8. Does not predict portal links.", "", "128"],
  direction: ["Direction", "Eight compass sectors from the reference. North is negative Z.", "0", "0"],
  x: ["X range", "Absolute X from origin, or signed offset from a structure. East is positive.", "-64", "64"],
  y: ["Y range", "Elevation from origin, or signed offset from a structure. Positive means above.", "60", "80"],
  z: ["Z range", "Absolute Z from origin, or signed offset from a structure. South is positive.", "-64", "64"],
  abs_x: ["X alignment", "Maximum sideways drift for a north-south line. Use 0 for exact alignment.", "", "4"],
  abs_z: ["Z alignment", "Maximum sideways drift for an east-west line. Use 0 for exact alignment.", "", "4"],
  abs_y: ["Vertical gap", "Absolute height difference, in either direction.", "", "8"],
  square: ["Square radius", "Largest X or Z gap. A maximum of 64 fits a 129-block square around the reference.", "", "64"],
  start_chunks: ["Start chunk gap", "Largest X or Z gap in start chunks. Min 1 requires distinct chunks. Max 0 alone requires the same chunk.", "1", ""],
  chunk_x: ["X in chunk", "Local X of the matched point, from west (0) to east (15).", "0", "0"],
  chunk_z: ["Z in chunk", "Local Z of the matched point, from north (0) to south (15).", "0", "0"],
  edge: ["Chunk edge clearance", "Distance to the nearest edge block. Use min 4 for room to build or max 0 alone for an edge.", "4", ""]
};
type Metric = keyof typeof metrics;
type RuleDraft = { metric: Metric; ref: number; min: string; max: string };
type PointRule = { metric: Metric; reference?: string; min?: number; max?: number };
function localMetric(m: Metric) { return ["chunk_x","chunk_z","edge"].includes(m); }

function referenceOptions(i: number, m: Metric) {
  if (localMetric(m)) return [-1];
  const dim = state.constraints[i].dimension;
  const peers = state.constraints.map((_,j)=>j).filter(j => {
    if (i===j) return false;
    const other = state.constraints[j].dimension;
    return m==="portal" ? other!==dim && other!=="end" && dim!=="end" : other===dim;
  });
  return m==="portal" || m==="start_chunks" ? peers : [-1,...peers];
}

function compilePoints(row: ConstraintRow, i: number): PointRule[] {
  return (row.rules ?? []).map(({metric,ref,min,max}) => {
    const label = row.id + " / " + metrics[metric][0];
    if (!referenceOptions(i,metric).includes(ref)) throw new Error(label + " needs a compatible reference.");
    const limit = metric==="edge" || metric==="direction" ? 7 : localMetric(metric) ? 15 :
      metric==="y" || metric==="abs_y" ? 383 : 400000000;
    const lower = ["x","y","z"].includes(metric) ? -limit : 0;
    const bound = (s:string) => {
      if (!s.trim()) return undefined;
      const v=Number(s);
      if (!Number.isInteger(v) || v<lower || v>limit) throw new Error(label + " requires integers from " + lower + " to " + limit + ".");
      return v;
    };
    const lo=bound(min), hi=bound(max);
    if (lo===undefined && hi===undefined) throw new Error(label + " needs at least one bound.");
    if (lo!==undefined && hi!==undefined && lo>hi) throw new Error(label + " minimum exceeds maximum.");
    return {metric, min:lo, max:hi, reference:ref<0 ? undefined : state.constraints[ref].id.trim() || "c"+(ref+1)};
  });
}

function ruleEditor(row: ConstraintRow, i: number): string {
  if (!advanced || !supportsModernPlacement(state.settings.mcVersion.trim())) return "";
  const options = Object.entries(metrics).map(([m,[label]]) => {
    const disabled = !referenceOptions(i,m as Metric).length;
    const hint = !disabled ? "" : m==="portal" ? " (needs Overworld + Nether)" : " (needs another structure)";
    return `<option value="${m}" ${disabled?"disabled":""}>${label}${hint}</option>`;
  }).join("");
  const rules = (row.rules ?? []).map(({metric:m,ref,min,max},k)=>{
    const [label,hint]=metrics[m];
    const refs=referenceOptions(i,m);
    const reference=localMetric(m) ? '<span>Inside chunk</span>' :
      `<select data-part="ref" aria-label="${label} reference">
        ${refs.includes(ref)?"":'<option selected disabled>Choose reference</option>'}
        ${refs.map(j=>{
          const other=state.constraints[j];
          const text=j<0?"Origin (0, 0, 0)":(other.id.trim()||"c"+(j+1))+" · "+other.structure.replaceAll("_"," ");
          return `<option value="${j}" ${j===ref?"selected":""}>${escapeHtml(text)}</option>`;
        }).join("")}</select>`;
    const helpId = `point-help-${i}-${k}`;
    const field=(part:string,value:string)=>`<label>${part}<input data-part="${part}" type="number" step="1" placeholder="Any" value="${escapeHtml(value)}" aria-label="${label} ${part}" aria-describedby="${helpId}"></label>`;
    return `<div class="point-rule" data-rule="${k}">
      <strong title="${escapeHtml(hint)}">${label}</strong>${reference}
      ${m==="direction" ? `<select class="compass" aria-label="Direction" aria-describedby="${helpId}" data-part="direction">${directions.map((d,j)=>`<option value="${j}" ${j===Number(min)?"selected":""}>${d}</option>`).join("")}</select>` : field("min",min)+field("max",max)}
      <button class="icon-button" data-action="drop-rule" aria-label="Remove ${label}"><i data-lucide="x"></i></button>
      <span id="${helpId}" hidden>${escapeHtml(hint)}</span>
    </div>`;
  }).join("");
  return `<div class="point-controls" data-owner="${i}">
    ${rules}
    <div class="point-tools"><select data-add-rule aria-label="Add filter to ${escapeHtml(row.id)}"><option value="">+ Add position filter</option>${options}</select>
    <button class="black-button small" data-action="distinct" data-index="${i}" title="Add another structure of this type in the same search area, with a different start chunk. Copies structure settings, excluding loot and position filters.">+ Distinct copy</button>
    ${hasHeight(row)?`<button class="black-button small" data-action="heights">Edit height</button>`:""}</div>
  </div>`;
}

function syncAdvanced() {
  if (modernQueryNeedsMixed()) {
    state.settings.scanMode="mixed";
    for (const row of state.constraints) row.mode="mixed";
  }
  renderAll();
}

document.addEventListener("input",event=>{
  const el=event.target;
  if (!(el instanceof HTMLInputElement || el instanceof HTMLSelectElement)) return;
  if (el instanceof HTMLInputElement && el.id==="advanced") {
    advanced=el.checked;
    localStorage.setItem("advanced",advanced?"on":"off");
    syncAdvanced();
    return;
  }
  const owner=el.closest<HTMLElement>("[data-owner]");
  if (!owner) return;
  const i=Number(owner.dataset.owner);
  const row=state.constraints[i];
  const rules=row.rules ??= [];
  if (el.hasAttribute("data-add-rule") && el.value) {
    const metric=el.value as Metric;
    const refs=referenceOptions(i,metric);
    const ref=["x","y","z","direction"].includes(metric)?-1:refs.find(j=>j>=0)??-1;
    const [, ,min,max]=metrics[metric];
    rules.push({metric,ref,min,max});
    syncAdvanced();
  } else if (el.dataset.part) {
    const rule=rules[Number(el.closest<HTMLElement>("[data-rule]")!.dataset.rule)];
    const value=el instanceof HTMLInputElement && el.validity.badInput ? "invalid" : el.value;
    switch (el.dataset.part) {
      case "direction": rule.min=rule.max=el.value; break;
      case "ref": rule.ref=Number(el.value); break;
      case "min": rule.min=value; break;
      case "max": rule.max=value; break;
    }
    updateCommandPreview();
  }
});

function hasHeight(row: ConstraintRow): boolean {
  return row.cover !== undefined || row.targetY !== undefined || row.levelIndex !== undefined;
}

function ringModesAvailable(): boolean {
  return supportsModernPlacement(state.settings.mcVersion.trim()) && !state.biomes.length && !state.loot.length &&
    state.constraints.length > 0 && state.constraints.every(row => row.structure === "stronghold" &&
      row.anchor.trim() !== "spawn" && !(advanced && (hasHeight(row) || row.rules?.length)));
}

function ringModeNote(): string {
  if (ringModesAvailable() && state.settings.scanMode === "placement")
    return "Placement uses only the GPU. Predicted eye counts can differ from generated portals.";
  if (ringModesAvailable() && state.settings.scanMode === "strict")
    return "Strict uses the selected Minecraft version for stronghold locations and portal checks.";
  return "Mixed checks stronghold eyes and libraries on the GPU. Use Strict to verify a portal with Minecraft.";
}

function modernQueryNeedsMixed(): boolean {
  if (ringModesAvailable()) return false;
  return supportsModernPlacement(state.settings.mcVersion.trim()) && (state.biomes.length > 0 || state.constraints.some(row =>
    row.anchor.trim() === "spawn" || (advanced && (hasHeight(row) || row.rules?.length)) || modernStructureNeedsMixed(row.structure) || structureSettingsNeedStrictStage(row)));
}

function structureRequiresStrict(structure: string): boolean {
  return structureOptionFor(structure)?.strictOnly === true;
}

function structuresForDimension(dimension: string): string[] {
  const normalized = normalizeDimensionName(dimension);
  return availableStructureOptions().filter((structure) => structure.dimension === normalized).map((structure) => structure.id);
}

function isExactLootVersion(version: string): boolean {
  const token = version.trim().toLowerCase();
  return token === "26.2" || token === "26.1.2" || token === "26.1.1" || token === "1.21.11";
}

function isLegacyLootVersion(version: string): boolean {
  const token = version.trim();
  return token === "1.17" || token === "1.17.1";
}

function supportedLootSourcesForVersion(version: string): string[] {
  if (supportsModernPlacement(version.trim())) {
    return ["ruined_portal", "ruined_portal_nether", "buried_treasure", "desert_pyramid", "shipwreck", "village_weaponsmith"];
  }
  return isExactLootVersion(version)
    ? exactLootSources
    : isLegacyLootVersion(version)
      ? ["buried_treasure", "desert_pyramid", "ruined_portal", "shipwreck"]
      : [];
}

function lootFamilyForSource(source: string): string {
  const canonical = canonicalLootSourceName(source);
  return lootSourceFamilies[normalizeName(source)] ?? lootSourceFamilies[canonical] ?? canonical;
}

function structureSettingsFamily(structure: string): string {
  return lootFamilyForSource(structure);
}

function structureSettingsDefinitionFor(structure: string): StructureSettingDefinition | undefined {
  return structureSettingDefinitions[structureSettingsFamily(structure)];
}

function optionIdsForGroup(group: StructureSettingGroup): Set<string> {
  return new Set(group.options.filter((option) => !option.disabled).map((option) => option.id));
}

function normalizedStructureSettings(
  structure: string,
  settings: ConstraintStructureSettings | undefined
): ConstraintStructureSettings {
  const def = structureSettingsDefinitionFor(structure);
  if (!def || !settings) {
    return {};
  }
  const out: ConstraintStructureSettings = {};
  for (const group of def.groups) {
    const allowed = optionIdsForGroup(group);
    const values = [...new Set(settings[group.id] ?? [])].filter((value) => allowed.has(value));
    if (values.length > 0) {
      out[group.id] = values;
    }
  }
  return out;
}

function settingsForConstraint(row: ConstraintRow): ConstraintStructureSettings {
  return normalizedStructureSettings(row.structure, row.structureSettings);
}

function selectedStructureSettingCount(row: ConstraintRow): number {
  return Object.values(settingsForConstraint(row)).reduce((sum, values) => sum + values.length, 0);
}

function structureSettingsNeedStrictStage(row: ConstraintRow): boolean {
  return selectedStructureSettingCount(row) > 0;
}

function selectedStructureSettingLabels(row: ConstraintRow): string[] {
  const def = structureSettingsDefinitionFor(row.structure);
  if (!def) {
    return [];
  }
  const settings = settingsForConstraint(row);
  const labels: string[] = [];
  for (const group of def.groups) {
    const selected = new Set(settings[group.id] ?? []);
    for (const option of group.options) {
      if (selected.has(option.id)) {
        labels.push(option.label);
      }
    }
  }
  return labels;
}

function effectiveStructureForConstraint(row: ConstraintRow): string {
  const base = normalizeName(row.structure || "village");
  // Modern placement uses the shared structure set. Check style on the selected start.
  if (base === "village" && supportsModernPlacement(state.settings.mcVersion.trim())) return base;
  const def = structureSettingsDefinitionFor(base);
  if (!def) {
    return base;
  }
  const settings = settingsForConstraint(row);
  for (const group of def.groups) {
    const selected = settings[group.id] ?? [];
    const enforced = group.options.filter((option) => selected.includes(option.id) && option.enforcedStructure);
    if (enforced.length === 1) {
      return enforced[0].enforcedStructure ?? base;
    }
  }
  return base;
}

function pruneConstraintStructureSettings(row: ConstraintRow): void {
  const normalized = settingsForConstraint(row);
  row.structureSettings = Object.keys(normalized).length > 0 ? normalized : undefined;
}

type LootTarget = Pick<ConstraintRow, "structure" | "dimension">;

function lootSourceFor(target: LootTarget | undefined, version: string): string | undefined {
  if (!target) return undefined;
  const dimension = normalizeDimensionName(target.dimension, defaultDimensionForStructure(target.structure));
  if (dimension !== defaultDimensionForStructure(target.structure)) return undefined;
  const family = lootFamilyForSource(target.structure);
  const source = family === "village" ? "village_weaponsmith"
    : family === "ruined_portal" && dimension === "nether" ? "ruined_portal_nether" : family;
  return supportedLootSourcesForVersion(version).includes(source) ? source : undefined;
}

function lootSourceOptions(source: string | undefined): string[] {
  return source ? ["auto", source, ...(source === "village_weaponsmith" ? ["blacksmith"] : [])] : [];
}

function lootItemsFor(source: string | undefined, version: string): string[] {
  if (!source) return [];
  const tables: Record<string, string[]> = isLegacyLootVersion(version) ? lootTables.legacy : lootTables.modern;
  return tables[source === "ruined_portal_nether" ? "ruined_portal" : source] ?? [];
}

function constraintRowById(id: string): ConstraintRow | undefined {
  return state.constraints.find((row) => row.id.trim() === id.trim());
}

function lootItemsForRow(row: LootRow): string[] {
  const version = state.settings.mcVersion;
  return lootItemsFor(lootSourceFor(constraintRowById(row.constraint), version), version);
}

function lootTargets(): ConstraintRow[] {
  return state.constraints.filter(row => row.id.trim() && lootSourceFor(row, state.settings.mcVersion));
}

const defaultVersion = "26.4";
const state: State = {
  context: null,
  running: false,
  paused: false,
  activeScanMode: "strict",
  resultStageFilter: "all",
  activeConstraintSettingsIndex: null,
  settings: {
    mcVersion: defaultVersion,
    ...smartSettings(defaultVersion),
    start: "",
    count: "1000000",
    maxPrint: "20",
    progressInterval: "0.25",
    outputMode: "lift64",
    upper16: "0",
    javaValidation: "auto",
    defaultAnchor: "origin",
    printClosest: false,
    terminalMode: false,
    gpuBackend: "auto",
    mixedQueueCapacity: "1000000",
    saveTxt: "",
    fixedCap: "128"
  },
  constraints: [{ id: "v1", structure: "village", dimension: "overworld", anchor: "origin", radius: "64", mode: "mixed" }],
  biomes: [],
  loot: [],
  foundSeeds: []
};

const seedIconUrl = new URL("../../assets/Seed.png", import.meta.url).href;
const iconSet = {
  Info,
  Activity,
  BookOpen,
  ArrowUpDown,
  Blocks,
  Camera,
  Copy,
  Cpu,
  Download,
  FolderOpen,
  Gauge,
  ListChecks,
  Map: MapIcon,
  PackageCheck,
  Pause,
  Play,
  Plus,
  Radar,
  Route,
  Settings: SettingsIcon,
  Square,
  Star,
  Terminal,
  Trash2,
  X
};

type DerivedRates = {
  stageARate: number;
  stageBRate: number;
  biomeRate: number;
  javaRate: number;
};

type RejectAccumulator = {
  t: number;
  stageA: number;
  stageB: number;
  biome: number;
  java: number;
};

const TELEMETRY_SERIES: SeriesDefinition[] = [
  { key: "rate", label: "Seeds / sec", color: "#7cd6ff", unit: "seeds/sec", visible: true, group: "primary" },
  { key: "rawPlacementRate", label: "Raw placement / sec", color: "#5bd0a5", unit: "seeds/sec", visible: true, group: "primary" },
  { key: "placementSurvivorRate", label: "Placement survivors / sec", color: "#72a8ff", unit: "seeds/sec", visible: true, group: "primary" },
  { key: "strictConsumedRate", label: "Strict consumed / sec", color: "#d19cff", unit: "seeds/sec", visible: true, group: "primary" },
  { key: "verifiedRate", label: "Verified / sec", color: "#f6d66b", unit: "seeds/sec", visible: true, group: "primary" },
  { key: "queueSaturation", label: "Queue %", color: "#ff8a8a", unit: "percent", visible: false, group: "primary" },
  { key: "queueSize", label: "Queue size", color: "#6fa8ff", visible: false, group: "primary" },
  { key: "queueCapacity", label: "Queue cap", color: "#4262a8", visible: false, group: "primary" },
  { key: "strictWorkers", label: "Strict workers", color: "#b4c2d4", visible: false, group: "primary" },
  { key: "droppedSurvivors", label: "Dropped survivors", color: "#ff5f72", visible: false, group: "primary" },
  { key: "outputCapDrops", label: "Output-cap drops", color: "#ff6f91", visible: false, group: "primary" },
  { key: "survivorCapDrops", label: "Survivor-cap drops", color: "#ff8f5f", visible: false, group: "primary" },
  { key: "queueDrops", label: "Queue drops", color: "#ffbe5f", visible: false, group: "primary" },
  { key: "adaptiveDrops", label: "Adaptive drops", color: "#ff5f5f", visible: false, group: "primary" },
  { key: "physicalCoverage", label: "Physical coverage", color: "#9ee493", unit: "percent", visible: false, group: "primary" },
  { key: "queueFullEvents", label: "Queue full events", color: "#ff8a8a", visible: false, group: "primary" },
  { key: "queuePushWaitMs", label: "Queue push wait", color: "#ffaa5b", unit: "ms", visible: false, group: "timing" },
  { key: "gpuUtil", label: "GPU busy", color: "#75d99c", unit: "percent", visible: false, group: "primary" },
  { key: "gpuPipelineFill", label: "GPU pipeline fill", color: "#7ee787", unit: "percent", visible: false, group: "primary" },
  { key: "gpuBatchKernelMs", label: "GPU batch kernel", color: "#9ad1ff", unit: "ms", visible: false, group: "timing" },
  { key: "gpuHostGapMs", label: "GPU host gap", color: "#ffcc7a", unit: "ms", visible: false, group: "timing" },
  { key: "gpuInflight", label: "GPU in-flight", color: "#b6e3ff", unit: "count", visible: false, group: "primary" },
  { key: "gpuSlots", label: "GPU slots", color: "#6f8cff", unit: "count", visible: false, group: "primary" },
  { key: "placementBatchSize", label: "Placement batch", color: "#a5d6ff", unit: "count", visible: false, group: "primary" },
  { key: "stageA", label: "Stage A rejects/s", color: "#f0a25b", unit: "rejects/sec", visible: false, group: "rejects" },
  { key: "stageB", label: "Stage B rejects/s", color: "#d19cff", unit: "rejects/sec", visible: false, group: "rejects" },
  { key: "biome", label: "Biome rejects/s", color: "#75d99c", unit: "rejects/sec", visible: false, group: "rejects" },
  { key: "java", label: "Java rejects/s", color: "#ff8a8a", unit: "rejects/sec", visible: false, group: "rejects" }
];

const telemetryStore = new TelemetryStore({ historyMs: 60_000 });
telemetryStore.registerSeriesBatch(TELEMETRY_SERIES);

let telemetryChart: LineChart | null = null;
let telemetryFpsVisible = false;
let lastRejectAcc: RejectAccumulator | null = null;

function deriveRejectRates(payload: ScannerProgress): DerivedRates {
  const now = performance.now();
  const stageA = nonNegativeNumber(payload.stage_a_rejects);
  const stageB = nonNegativeNumber(payload.stage_b_exact_rejects);
  const biome = nonNegativeNumber(payload.biome_rejected ?? payload.stage_c_biome_rejects);
  const java = nonNegativeNumber(payload.java_worldgen_rejected);

  const previous = lastRejectAcc;
  lastRejectAcc = { t: now, stageA, stageB, biome, java };

  if (!previous) {
    return { stageARate: 0, stageBRate: 0, biomeRate: 0, javaRate: 0 };
  }
  const dt = (now - previous.t) / 1000;
  if (dt <= 0) {
    return { stageARate: 0, stageBRate: 0, biomeRate: 0, javaRate: 0 };
  }
  const safe = (current: number, prior: number): number => {
    const delta = current - prior;
    return delta > 0 ? delta / dt : 0;
  };
  return {
    stageARate: safe(stageA, previous.stageA),
    stageBRate: safe(stageB, previous.stageB),
    biomeRate: safe(biome, previous.biome),
    javaRate: safe(java, previous.java)
  };
}

function resetRejectAccumulator(): void {
  lastRejectAcc = null;
}

function nonNegativeNumber(value: unknown): number {
  const n = Number(value ?? 0);
  return Number.isFinite(n) && n >= 0 ? n : 0;
}

function installDevPreviewApi(): void {
  if (window.helixSeed || !import.meta.env.DEV) {
    return;
  }

  const progressCallbacks: Array<(payload: ScannerProgress) => void> = [];
  const lineCallbacks: Array<(line: string) => void> = [];
  const seedCallbacks: Array<(seed: string) => void> = [];
  const exitCallbacks: Array<(payload: { code: number | null; signal: NodeJS.Signals | null }) => void> = [];
  let timers: number[] = [];

  const clearTimers = (): void => {
    for (const timer of timers) {
      window.clearTimeout(timer);
    }
    timers = [];
  };

  window.helixSeed = {
    installUpdate: async () => undefined,
    onUpdate: () => undefined,
    getContext: async () => ({
      repoRoot: "dev-preview",
      scannerPath: "dev-preview",
      scannerExists: true,
      packaged: false
    }),
    openPath: async () => undefined,
    openExternal: async (url: string) => {
      window.open(url, "_blank");
    },
    openDocs: async () => {
      window.open("guide.html", "helixseed-docs", "width=980,height=820");
    },
    startScan: async (request) => {
      clearTimers();
      lineCallbacks.forEach((callback) => callback(`[dev] ${request.args.join(" ")}`));
      progressCallbacks.forEach((callback) => callback({ processed: 0, total: 1000000, pct: 0, rate_sps: 0 }));
      timers.push(
        window.setTimeout(() => {
          progressCallbacks.forEach((callback) =>
            callback({ processed: 250000, total: 1000000, pct: 25, rate_sps: 720000, stage_a_survivors: 12 })
          );
        }, 250),
        window.setTimeout(() => {
          seedCallbacks.forEach((callback) => callback("raw=123456789 lift64=987654321"));
          progressCallbacks.forEach((callback) =>
            callback({ processed: 1000000, total: 1000000, pct: 100, rate_sps: 980000, stage_a_survivors: 18, cpu_hits: 1, done: true })
          );
          exitCallbacks.forEach((callback) => callback({ code: 0, signal: null }));
        }, 600)
      );
      return { ok: true, command: request.args.join(" "), scannerPath: "dev-preview", repoRoot: "dev-preview" };
    },
    previewArea: async () => { throw new Error('Open the desktop app for area maps.'); },
    inspectSeed: async () => { throw new Error("Open the desktop app to inspect structure starts."); },
    stopScan: async () => {
      clearTimers();
      exitCallbacks.forEach((callback) => callback({ code: 0, signal: null }));
      return true;
    },
    sendControl: async () => true,
    onProgress: (callback) => {
      progressCallbacks.push(callback);
      return () => progressCallbacks.splice(progressCallbacks.indexOf(callback), 1);
    },
    onLine: (callback) => {
      lineCallbacks.push(callback);
      return () => lineCallbacks.splice(lineCallbacks.indexOf(callback), 1);
    },
    onSeed: (callback) => {
      seedCallbacks.push(callback);
      return () => seedCallbacks.splice(seedCallbacks.indexOf(callback), 1);
    },
    onExit: (callback) => {
      exitCallbacks.push(callback);
      return () => exitCallbacks.splice(exitCallbacks.indexOf(callback), 1);
    }
  } satisfies HelixSeedApi;
}

installDevPreviewApi();

const $ = <T extends HTMLElement>(selector: string): T => {
  const node = document.querySelector<T>(selector);
  if (!node) {
    throw new Error(`Missing element: ${selector}`);
  }
  return node;
};

function escapeHtml(value: unknown): string {
  return String(value)
    .replace(/&/gu, "&amp;")
    .replace(/</gu, "&lt;")
    .replace(/>/gu, "&gt;")
    .replace(/"/gu, "&quot;")
    .replace(/'/gu, "&#39;");
}

async function copyText(value: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch {
    const fallback = document.createElement("textarea");
    fallback.value = value;
    fallback.setAttribute("readonly", "true");
    fallback.style.position = "fixed";
    fallback.style.left = "-9999px";
    fallback.style.opacity = "0";
    document.body.append(fallback);
    fallback.focus();
    fallback.select();
    try {
      return document.execCommand("copy");
    } finally {
      fallback.remove();
    }
  }
}

function dropdownValues(values: string[], selected: string): string[] {
  const normalized = selected.trim();
  const all = values.includes(normalized) ? values : [normalized, ...values];
  return all.filter(Boolean);
}

function attrList(attrs: Record<string, string>): string {
  return Object.entries(attrs)
    .map(([key, value]) => `${key}="${escapeHtml(value)}"`)
    .join(" ");
}

function dropdownControl(
  values: string[],
  selected: string,
  attrs: Record<string, string>,
  controlAttrs: Record<string, string> = {}
): string {
  const normalized = selected.trim();
  const options = dropdownValues(values, normalized);
  const optionsData = options.map((value) => value.replace(/\\/gu, "\\\\").replace(/\|/gu, "\\|")).join("|");
  const items = options
    .map(
      (value) => `
        <button class="dropdown-option${value === normalized ? " selected" : ""}" type="button" role="option" data-value="${escapeHtml(value)}" aria-selected="${value === normalized ? "true" : "false"}">${escapeHtml(value)}</button>
      `
    )
    .join("");
  const label = options.includes(normalized) ? normalized : options[0] ?? "Select";
  return `
    <div class="dropdown-control" data-dropdown data-options="${escapeHtml(optionsData)}" ${attrList(controlAttrs)}>
      <input type="hidden" ${attrList(attrs)} value="${escapeHtml(normalized)}" />
      <button class="dropdown-button" type="button" aria-haspopup="listbox" aria-expanded="false">${escapeHtml(label)}</button>
      <div class="dropdown-menu" role="listbox">${items}</div>
    </div>
  `;
}

let openDropdown: HTMLElement | null = null;

function parseDropdownOptions(control: HTMLElement): string[] {
  const input = control.querySelector<HTMLInputElement>('input[type="hidden"]');
  const values: string[] = [];
  let escaped = false;
  let current = "";
  for (const char of control.dataset.options ?? "") {
    if (escaped) {
      current += char;
      escaped = false;
    } else if (char === "\\") {
      escaped = true;
    } else if (char === "|") {
      if (current) {
        values.push(current);
      }
      current = "";
    } else {
      current += char;
    }
  }
  if (current) {
    values.push(current);
  }
  if (input?.value && !values.includes(input.value)) {
    values.unshift(input.value);
  }
  return values;
}

function filterDropdownOptions(control: HTMLElement): void {
  const search = control.querySelector<HTMLInputElement>(".dropdown-search");
  const menu = control.querySelector<HTMLElement>(".dropdown-menu");
  if (!menu) {
    return;
  }
  const query = normalizeName(search?.value ?? "");
  let visible = 0;
  menu.querySelectorAll<HTMLButtonElement>(".dropdown-option").forEach((item) => {
    const value = normalizeName(item.dataset.value ?? item.textContent ?? "");
    const show = query.length === 0 || value.includes(query);
    item.hidden = !show;
    if (show) {
      visible += 1;
    }
  });
  let empty = menu.querySelector<HTMLElement>(".dropdown-empty");
  if (!empty) {
    empty = document.createElement("div");
    empty.className = "dropdown-empty";
    empty.textContent = "No matches";
    menu.append(empty);
  }
  empty.hidden = visible !== 0;
}

function closeDropdown(): void {
  if (!openDropdown) {
    return;
  }
  openDropdown.classList.remove("open");
  openDropdown.querySelector<HTMLButtonElement>(".dropdown-button")?.setAttribute("aria-expanded", "false");
  openDropdown = null;
}

function syncDropdownControl(control: HTMLElement): void {
  const input = control.querySelector<HTMLInputElement>('input[type="hidden"]');
  const button = control.querySelector<HTMLButtonElement>(".dropdown-button");
  const menu = control.querySelector<HTMLElement>(".dropdown-menu");
  if (!input || !button || !menu) {
    return;
  }
  const values = parseDropdownOptions(control);
  const selected = values.includes(input.value) ? input.value : values[0] ?? input.value;
  if (selected !== input.value) {
    input.value = selected;
  }
  button.textContent = selected || "Select";
  button.title = selected || "Select";
  const label = control.dataset.label || control.closest("label")?.firstChild?.textContent?.trim();
  if (label) button.setAttribute("aria-label", label + ", " + button.title);
  menu.innerHTML = "";
  if (control.dataset.searchable === "true") {
    const search = document.createElement("input");
    search.type = "search";
    search.className = "dropdown-search";
    search.placeholder = control.dataset.searchPlaceholder ?? "Search";
    search.autocomplete = "off";
    search.spellcheck = false;
    menu.append(search);
  }
  values.forEach((value) => {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "dropdown-option";
    item.role = "option";
    item.dataset.value = value;
    item.textContent = value;
    const active = value === selected;
    item.classList.toggle("selected", active);
    item.setAttribute("aria-selected", active ? "true" : "false");
    menu.append(item);
  });
  filterDropdownOptions(control);
}

function syncDropdowns(root: ParentNode = document): void {
  root.querySelectorAll<HTMLElement>(".grid-table").forEach((table) => {
    const headings = table.querySelectorAll(".grid-head");
    table.querySelectorAll<HTMLElement>(".grid-row").forEach((row, i) => {
      row.querySelectorAll<HTMLElement>(":scope > input, :scope > .dropdown-control").forEach((field, j) => {
        const name = headings[j].textContent || "";
        const wrapper = document.createElement("div");
        wrapper.className = "grid-field";
        wrapper.dataset.heading = name;
        field.replaceWith(wrapper);
        wrapper.append(field);
        field.dataset.label = name + ", row " + (i + 1);
        if (field instanceof HTMLInputElement) field.setAttribute("aria-label", field.dataset.label);
      });
    });
  });
  root.querySelectorAll<HTMLElement>("[data-dropdown]").forEach((control) => syncDropdownControl(control));
}

function showDropdown(control: HTMLElement, button: HTMLButtonElement): void {
  syncDropdownControl(control);
  const menu = control.querySelector<HTMLElement>(".dropdown-menu")!;
  const bounds = control.closest(".left-rail, .tab-panel")?.getBoundingClientRect();
  const rect = button.getBoundingClientRect();
  const below = (bounds?.bottom ?? window.innerHeight) - rect.bottom - 8;
  const above = rect.top - (bounds?.top ?? 0) - 8;
  const flip = below < 220 && above > below;
  menu.style.top = flip ? "auto" : "calc(100% + 4px)";
  menu.style.bottom = flip ? "calc(100% + 4px)" : "auto";
  menu.style.maxHeight = Math.min(220, flip ? above : below) + "px";
  control.classList.add("open");
  button.setAttribute("aria-expanded", "true");
  openDropdown = control;
  menu.querySelector<HTMLInputElement>(".dropdown-search")?.focus();
}

function setDropdownValue(control: HTMLElement, value: string): void {
  const input = control.querySelector<HTMLInputElement>('input[type="hidden"]');
  if (!input) {
    return;
  }
  input.value = value;
  syncDropdownControl(control);
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.dispatchEvent(new Event("change", { bubbles: true }));
  const { collection, index, field } = input.dataset;
  const current = control.isConnected ? control : document.querySelector(
    '[data-collection="' + collection + '"][data-index="' + index + '"][data-field="' + field + '"]'
  )?.closest("[data-dropdown]");
  current?.querySelector<HTMLButtonElement>(".dropdown-button")?.focus({ preventScroll: true });
}

document.addEventListener("click", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLElement)) {
    closeDropdown();
    return;
  }
  const option = target.closest<HTMLElement>(".dropdown-option");
  if (option) {
    const control = option.closest<HTMLElement>("[data-dropdown]");
    if (control) {
      setDropdownValue(control, option.dataset.value ?? "");
      closeDropdown();
    }
    return;
  }
  const button = target.closest<HTMLButtonElement>(".dropdown-button");
  if (button) {
    const control = button.closest<HTMLElement>("[data-dropdown]");
    if (!control) {
      closeDropdown();
      return;
    }
    const opening = !control.classList.contains("open");
    closeDropdown();
    if (opening) {
      showDropdown(control, button);
    }
    return;
  }
  if (!target.closest("[data-dropdown]")) {
    closeDropdown();
  }
});

document.addEventListener("input", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLInputElement) || !target.classList.contains("dropdown-search")) {
    return;
  }
  const control = target.closest<HTMLElement>("[data-dropdown]");
  if (control) {
    filterDropdownOptions(control);
  }
});

document.addEventListener("keydown", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLElement)) {
    return;
  }
  const button = target.closest<HTMLButtonElement>(".dropdown-button");
  if (!button) {
    if (event.key === "Escape") {
      openDropdown?.querySelector<HTMLButtonElement>(".dropdown-button")?.focus();
      closeDropdown();
    }
    return;
  }
  const control = button.closest<HTMLElement>("[data-dropdown]");
  if (!control) {
    return;
  }
  if (event.key === "Escape") {
    closeDropdown();
    return;
  }
  if ((event.key === "ArrowUp" || event.key === "ArrowDown") && control.classList.contains("open")) {
    event.preventDefault();
    const input = control.querySelector<HTMLInputElement>('input[type="hidden"]');
    const values = parseDropdownOptions(control);
    if (!input || values.length === 0) {
      return;
    }
    const current = Math.max(0, values.indexOf(input.value));
    const delta = event.key === "ArrowDown" ? 1 : -1;
    setDropdownValue(control, values[(current + delta + values.length) % values.length]);
    return;
  }
  if (event.key === "Enter" || event.key === " " || event.key === "ArrowDown") {
    event.preventDefault();
    const opening = !control.classList.contains("open");
    closeDropdown();
    if (opening) {
      showDropdown(control, button);
    }
    return;
  }
});

function normalizeId(value: string): string {
  return value.trim();
}

function normalizeName(value: string): string {
  return value.trim().toLowerCase().replace(/[\s-]+/gu, "_");
}

function parseNumberText(value: string, field: string, min?: number): number {
  const raw = value.trim();
  if (!raw) {
    throw new Error(`${field} is required.`);
  }
  const n = Number.parseInt(raw, raw.startsWith("0x") ? 16 : 10);
  if (!Number.isFinite(n)) {
    throw new Error(`Invalid integer for ${field}: ${value}`);
  }
  if (min !== undefined && n < min) {
    throw new Error(`${field} must be >= ${min}.`);
  }
  return n;
}

function parseBigIntText(value: string, field: string, min?: bigint): bigint {
  const raw = value.trim();
  if (!raw) {
    throw new Error(`${field} is required.`);
  }
  try {
    const n = BigInt(raw);
    if (min !== undefined && n < min) {
      throw new Error(`${field} must be >= ${min.toString()}.`);
    }
    return n;
  } catch (error) {
    if (error instanceof Error && error.message.includes("must be")) {
      throw error;
    }
    throw new Error(`Invalid integer for ${field}: ${value}`);
  }
}

function parseChoice<T extends string>(value: string, allowed: readonly T[], field: string): T {
  const normalized = value.trim();
  if ((allowed as readonly string[]).includes(normalized)) {
    return normalized as T;
  }
  throw new Error(`${field} must be one of: ${allowed.join(", ")}.`);
}

function parseLootRequirements(text: string): Record<string, number> {
  const required: Record<string, number> = Object.create(null);
  const parts = text.split(",").map((part) => part.trim()).filter(Boolean);
  if (parts.length === 0) {
    throw new Error("Loot filters need at least one required item.");
  }
  for (const part of parts) {
    const entry = part.replace(/^minecraft:/iu, "");
    const [rawItem, rawCount] = entry.includes(":") ? entry.split(/:(?=[^:]*$)/u) : [entry, "1"];
    const item = normalizeName(rawItem);
    if (!item) {
      throw new Error("Loot requirements need item names like diamond:2.");
    }
    const count = parseNumberText(rawCount || "1", `loot count for ${item}`, 1);
    required[item] = (required[item] ?? 0) + count;
  }
  return required;
}

function validateLootFilterRows(
  lootRows: LootRow[],
  constraintRows: ConstraintRow[],
  version: string
): void {
  const constraintsById = new Map(constraintRows.map((row) => [row.id.trim(), row]));
  for (const [index, row] of lootRows.entries()) {
    if (!row.constraint.trim() && !row.required.trim()) {
      continue;
    }
    const constraint = constraintsById.get(row.constraint.trim());
    if (!constraint) {
      throw new Error(`Loot row ${index + 1} references a missing constraint.`);
    }
    const source = lootSourceFor(constraint, version);
    if (!source) {
      throw new Error(`Loot row ${index + 1} has no supported loot for ${constraint.structure} in ${constraint.dimension} (MC ${version}).`);
    }
    const selected = canonicalLootSourceName(row.source || "auto");
    if (selected !== "auto" && selected !== source &&
        !(source === "ruined_portal_nether" && selected === "ruined_portal")) {
      throw new Error(`Loot row ${index + 1} requires ${source} for ${constraint.id} in ${constraint.dimension}.`);
    }
    const items = lootItemsFor(source, version);
    const invalid = Object.keys(parseLootRequirements(row.required)).filter(item => !items.includes(item));
    if (invalid.length) {
      throw new Error(`${invalid.join(", ")} cannot appear in ${source} loot for ${constraint.id} (${constraint.dimension}, MC ${version}).`);
    }
  }
}

function validateQueryLootFilters(query: QueryObject, version: string): void {
  const rows = query.loot_filters.map((row) => ({
    constraint: row.constraint,
    source: row.structure,
    required: Object.entries(row.required).map(([item, count]) => `${item}:${count}`).join(",")
  }));
  const constraints = query.constraints.map((row): ConstraintRow => ({
      id: row.id,
      structure: row.structure,
      dimension: normalizeDimensionName(row.dimension),
      anchor: row.within.anchor,
      radius: String(row.within.radius),
      mode: row.mode === "placement" ? "placement" : row.mode === "mixed" ? "mixed" : "strict",
      structureSettings: row.structure_settings
    }));
  for (const [index, row] of constraints.entries()) {
    if (structureRequiresStrict(row.structure) && row.mode !== "strict") {
      throw new Error(`Constraint ${row.id || index + 1}: ${row.structure} requires strict mode.`);
    }
  }
  validateLootFilterRows(rows, constraints, version);
}

function currentConstraintAnchors(): string[] {
  const ids = state.constraints.map((row) => row.id.trim()).filter(Boolean).map((id) => `constraint:${id}`);
  return ["origin", "spawn", ...ids];
}

function buildBuilderQuery(): QueryObject {
  const seen = new Set<string>();
  const constraints = state.constraints
    .filter((row) => row.id.trim() || row.structure.trim())
    .map((row, index) => {
      const id = normalizeId(row.id || `c${index + 1}`);
      if (seen.has(id)) {
        throw new Error(`Duplicate constraint id: ${id}`);
      }
      seen.add(id);
      pruneConstraintStructureSettings(row);
      const structure = effectiveStructureForConstraint(row);
      if (structureRequiresStrict(structure)) {
        row.mode = "strict";
      }
      let mode: ConstraintRow["mode"] = row.mode === "placement" ? "placement" : row.mode === "mixed" ? "mixed" : "strict";
      if (ringModesAvailable()) {
        mode = row.mode = state.settings.scanMode;
      } else if (supportsModernPlacement(state.settings.mcVersion.trim()) &&
          (modernStructureNeedsMixed(structure) || structureSettingsNeedStrictStage(row))) {
        mode = row.mode = "mixed";
      } else if (structureSettingsNeedStrictStage(row) && mode === "placement") {
        mode = state.settings.scanMode === "mixed" ? "mixed" : "strict";
        row.mode = mode;
      }
      if (structureRequiresStrict(structure) && mode !== "strict") {
        throw new Error(`${structure} requires strict mode.`);
      }
      if (!ringModesAvailable() && structureSettingsNeedStrictStage(row) && mode === "placement") {
        throw new Error(`${structure} settings require strict or mixed mode.`);
      }
      const constraint: QueryConstraint = {
        id,
        structure,
        dimension: normalizeDimensionName(row.dimension, defaultDimensionForStructure(row.structure || "village")),
        mode,
        within: {
          anchor: row.anchor.trim() || "origin",
          radius: parseNumberText(row.radius, `radius for ${id}`, 1)
        },
        required: true,
        track_found: false
      };
      if (advanced && row.rules?.length) {
        if (!supportsModernPlacement(state.settings.mcVersion.trim()))
          throw new Error("Position filters require Minecraft 26.x.");
        constraint.mode="mixed";
        constraint.point_rules=compilePoints(row,state.constraints.indexOf(row));
      }
      if (advanced && hasHeight(row)) {
        if (!supportsModernPlacement(state.settings.mcVersion.trim()))
          throw new Error("Clear Heights or use Minecraft 26.x.");
        constraint.mode = "mixed";
        constraint.target_y = row.targetY;
        constraint.terrain_cover = row.cover;
        if (row.levelIndex !== undefined) {
          const ref = state.constraints[row.levelIndex];
          constraint.level_with = ref.id.trim() || "c" + (row.levelIndex + 1);
          constraint.level_tolerance = row.levelTolerance ?? 0;
        }
      }
      const structureSettings = settingsForConstraint(row);
      if (Object.keys(structureSettings).length > 0) {
        constraint.structure_settings = structureSettings;
      }
      return constraint;
    });

  const biome_filters = state.biomes
    .filter((row) => row.allowed.trim())
    .map((row, index) => ({
      point: row.point.trim() || "origin",
      dimension: normalizeDimensionName(row.dimension),
      y: parseNumberText(row.y, `biome row ${index + 1} y`),
      radius: parseNumberText(row.radius, `biome row ${index + 1} radius`, 0),
      allowed: row.allowed.split(",").map(normalizeName).filter(Boolean)
    }));

  const loot_filters = state.loot
    .filter((row) => row.constraint.trim() || row.required.trim())
    .map((row, index) => {
      const constraint = row.constraint.trim();
      if (!constraint) {
        throw new Error(`Loot row ${index + 1} is missing a constraint id.`);
      }
      const constraintRow = constraintRowById(constraint);
      const autoSource = lootSourceFor(constraintRow, state.settings.mcVersion);
      return {
        constraint,
        structure: normalizeName(row.source || "auto") === "auto"
          ? autoSource ?? "auto"
          : canonicalLootSourceName(row.source),
        required: parseLootRequirements(row.required)
      };
    });

  if (constraints.length === 0 && biome_filters.length === 0 && loot_filters.length === 0) {
    throw new Error("Add at least one constraint, biome filter, or loot filter.");
  }

  const needsLosslessPerformance = queryNeedsLosslessPerformance(
    constraints,
    biome_filters,
    loot_filters,
    false,
    state.settings.safetyCompleteness
  );

  return {
    version: 1,
    logic: "and",
    anchor: { type: state.settings.defaultAnchor },
    constraints,
    biome_filters,
    loot_filters,
    control_ops: [],
    output: { detail: "matched_set" },
    safety: { completeness: state.settings.safetyCompleteness },
    performance: {
      strict_workers: parseNumberText(state.settings.strictWorkers, "strict workers", 0),
      execution_mode: state.settings.executionMode,
      compiled_stage_a_mode: state.settings.stageAMode,
      candidate_cap_mode: needsLosslessPerformance ? "none" : state.settings.candidateCapMode,
      strict_surrogate: needsLosslessPerformance ? "off" : state.settings.strictSurrogate,
      fixed_cap: parseNumberText(state.settings.fixedCap, "fixed cap", 1)
    }
  };
}

function buildCompiled(preview = false): CompiledScan {
  const compiled: CompiledScan = { query: buildBuilderQuery() as QueryObject, scan: {} };
  if (preview) {
    compiled.scan.scanMode = "mixed";
    for (const constraint of compiled.query.constraints) constraint.mode = "mixed";
    const filter = compiled.query.loot_filters[0];
    if (filter?.structure === "shipwreck") {
      const treasure = new Set(["iron_ingot","gold_ingot","emerald","diamond","experience_bottle","iron_nugget","gold_nugget","lapis_lazuli"]);
      if (Object.keys(filter.required).some(id => !treasure.has(id))) {
        throw new Error("GPU preview only supports shipwreck treasure items. Use Run for map and supply chests.");
      }
    }
  }
  if (supportsModernPlacement(state.settings.mcVersion.trim())) {
    if (compiled.query.biome_filters.length) compiled.scan.scanMode = "mixed";
    for (const constraint of compiled.query.constraints) {
      if (ringModesAvailable()) continue;
      if (constraint.within.anchor !== "spawn" && constraint.target_y === undefined && !constraint.terrain_cover && !constraint.level_with && !constraint.point_rules?.length && !modernStructureNeedsMixed(constraint.structure) && !Object.keys(constraint.structure_settings ?? {}).length) continue;
      constraint.mode = "mixed";
      compiled.scan.scanMode = "mixed";
    }
  }
  // Normalize before launching so older packaged scanners also preserve hits.
  const perf = compiled.query.performance;
  if (/^light-?speed$/iu.test(perf.strict_surrogate) ||
      (supportsModernPlacement(state.settings.mcVersion.trim()) &&
       (compiled.scan.scanMode ?? state.settings.scanMode) === "mixed")) {
    perf.strict_surrogate = "off";
    perf.candidate_cap_mode = "none";
    compiled.scan.mixedSurvivorCap = "0";
    compiled.scan.mixedAdaptiveThrottling = false;
  }
  validateQueryLootFilters(compiled.query, state.settings.mcVersion);
  return compiled;
}

function buildQuery(): unknown {
  return buildCompiled().query;
}

function buildArgs(overrides: ScanOverrides = {}, query?: QueryObject | { loot_filters?: unknown[] }): string[] {
  const settings = { ...state.settings, ...overrides };
  const args: string[] = [];
  const start = settings.start.trim();
  if (start) {
    args.push("--start", parseBigIntText(start, "start seed").toString());
  }

  const count = parseBigIntText(settings.count, "count", 1n);
  if (count > ((1n << 64n) - 1n)) {
    throw new Error("count cannot exceed 18446744073709551615 seeds.");
  }
  args.push("--count", count.toString());
  const scanMode = parseChoice(settings.scanMode, ["placement", "strict", "mixed"] as const, "scan mode");
  args.push("--scan-mode", scanMode);

  const batch = settings.batchSize.trim().toLowerCase();
  if (batch === "balanced" || batch === "max") {
    args.push("--batch-size", batch);
  } else {
    const batchSize = parseBigIntText(batch, "batch size", 1n);
    if (batchSize > 4294967295n) {
      throw new Error("batch size cannot exceed 4294967295 seeds.");
    }
    args.push("--batch-size", batchSize.toString());
  }

  args.push("--max-print", parseNumberText(settings.maxPrint, "max print", 1).toString());
  args.push("--mc-version", settings.mcVersion.trim() || "26.4");
  args.push("--execution-mode", parseChoice(settings.executionMode, ["auto", "scalar", "simd-x4", "simd-x8", "max-throughput"] as const, "execution mode"));
  args.push("--compiled-stage-a-mode", parseChoice(settings.stageAMode, ["auto", "single", "multi", "cpu-a5", "gpu-off"] as const, "Stage A mode"));
  args.push("--gpu-pipeline", parseChoice(settings.gpuPipeline, ["auto", "async", "sync"] as const, "GPU pipeline"));
  args.push("--gpu-backend", parseChoice(settings.gpuBackend, ["auto", "cuda", "opencl"] as const, "GPU backend"));
  args.push("--gpu-inflight-batches", parseChoice(settings.gpuInflightBatches, ["auto", "1", "2", "3", "4", "5", "6", "7", "8"] as const, "GPU in-flight batches"));
  args.push("--java-cubiomes-validation", parseChoice(settings.javaValidation, ["auto", "off", "strict"] as const, "Java validation"));
  args.push("--completeness", parseChoice(settings.safetyCompleteness, ["exact", "approximate"] as const, "completeness"));
  args.push("--progress-interval", String(Math.max(0.1, Number(settings.progressInterval) || 1)));

  const workers = parseNumberText(settings.strictWorkers, "strict workers", 0);
  if (workers > 0) {
    args.push("--strict-workers", String(workers));
  }
  args.push("--mixed-queue-capacity", parseBigIntText(settings.mixedQueueCapacity, "mixed queue capacity", 1n).toString());
  const hasLoot = Array.isArray(query?.loot_filters) && query.loot_filters.length > 0;
  const needsLosslessPerformance = query != null && "constraints" in query
    ? queryNeedsLosslessPerformance(
        query.constraints,
        query.biome_filters,
        query.loot_filters,
        false,
        query.safety?.completeness === "approximate" ? "approximate" : "exact"
      )
    : hasLoot;
  args.push("--mixed-survivor-cap", needsLosslessPerformance ? "0" : parseNumberText(settings.mixedSurvivorCap, "mixed survivor cap", 0).toString());
  args.push("--mixed-adaptive-throttling", settings.mixedAdaptiveThrottling ? "on" : "off");
  if (settings.saveTxt.trim()) {
    args.push("--save-txt", settings.saveTxt.trim());
  }
  if (settings.terminalMode) args.push("--terminal-mode");
  if (settings.printClosest) {
    args.push("--print-closest");
  }

  if (!hasLoot || supportsModernPlacement(settings.mcVersion.trim())) {
    const outputMode = settings.outputMode === "world64" ? "both" : settings.outputMode;
    if (supportsModernPlacement(settings.mcVersion.trim()) && outputMode === "raw") args.push("--output-mode", "raw");
    if (outputMode !== "raw") {
      args.push("--output-mode", outputMode);
      const upper16 = parseNumberText(settings.upper16, "upper16");
      if (!supportsModernPlacement(settings.mcVersion.trim()) || upper16 !== 0 || !start || BigInt.asUintN(64, BigInt(start)) < (1n << 48n)) {
        args.push("--upper16", upper16.toString());
      }
    }
  }
  return args;
}

function quoteArg(value: string): string {
  if (!/[ \t"]/u.test(value)) {
    return value;
  }
  return `"${value.replace(/\\/gu, "\\\\").replace(/"/gu, '\\"')}"`;
}

function commandPreview(): string {
  const scanner = state.context?.scannerPath ?? "native\\scanner_native.exe";
  const compiled = buildCompiled();
  return [scanner, "--query-file", "<compiled-query>", ...buildArgs(compiled.scan, compiled.query), "--control-stdin", "--stream-seeds"]
    .map(quoteArg)
    .join(" ");
}

function updateCommandPreview(): void {
  const preview = $("#command-preview");
  const warning = $("#command-warning");
  try {
    buildQuery();
    preview.textContent = commandPreview();
    preview.classList.remove("invalid");
    warning.hidden = true;
    $("#action-error").hidden = true;
  } catch (error) {
    preview.textContent = error instanceof Error ? error.message : String(error);
    preview.classList.add("invalid");
    warning.hidden = false;
  }
}

function syncControlsFromState(): void {
  document.querySelectorAll<HTMLInputElement>("[data-setting]").forEach((node) => {
    const key = node.dataset.setting as keyof Settings;
    const value = state.settings[key];
    if (node instanceof HTMLInputElement && node.type === "checkbox") {
      node.checked = Boolean(value);
    } else {
      node.value = String(value);
    }
  });
  syncScanControls();
}

function syncScanControls(): void {
  const modern = supportsModernPlacement(state.settings.mcVersion.trim());
  const requiresMixed = modernQueryNeedsMixed();
  const mode = $<HTMLInputElement>('[data-setting="scanMode"]').closest<HTMLElement>("[data-dropdown]");
  if (mode) mode.dataset.options = ringModesAvailable() ? "placement|mixed|strict" : requiresMixed ? "mixed" : modern ? "placement|mixed" : "placement|strict|mixed";
  const count = state.constraints.filter(hasHeight).length;
  const heights = $<HTMLButtonElement>('[data-action="heights"]');
  $<HTMLInputElement>("#advanced").checked=advanced;
  heights.hidden=!advanced;
  heights.disabled = !state.constraints.length || (!modern && !count);
  heights.title = modern ? "Set Y coordinates and relative heights" : "Heights require Minecraft 26.x";
  heights.querySelector("span")!.textContent = count ? "Heights (" + count + ")" : "Heights";
  heights.classList.toggle("has-heights", count > 0);
}

type LootAutocompleteToken = {
  start: number;
  end: number;
  leading: string;
  name: string;
  count: string;
};

let lootAutocompleteMenu: HTMLDivElement | null = null;
let activeLootAutocompleteInput: HTMLInputElement | null = null;
let activeLootAutocompleteItems: string[] = [];

function lootLabel(value: string): string {
  return value
    .split("_")
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function lootTokenForInput(input: HTMLInputElement): LootAutocompleteToken {
  const value = input.value;
  const cursor = input.selectionStart ?? value.length;
  const start = value.lastIndexOf(",", Math.max(0, cursor - 1)) + 1;
  const nextComma = value.indexOf(",", cursor);
  const end = nextComma === -1 ? value.length : nextComma;
  const raw = value.slice(start, end);
  const leading = raw.match(/^\s*/u)?.[0] ?? "";
  const core = raw.trim().replace(/^minecraft:/iu, "");
  const colonIndex = core.indexOf(":");
  const name = colonIndex === -1 ? core : core.slice(0, colonIndex);
  const count = colonIndex === -1 ? "1" : core.slice(colonIndex + 1).trim() || "1";
  return { start, end, leading, name, count };
}

function validateLootInput(input: HTMLInputElement): void {
  const row = state.loot[Number(input.dataset.index)];
  if (!row) return;
  let message = "";
  try {
    validateLootFilterRows([row], state.constraints, state.settings.mcVersion);
  } catch (error) {
    message = error instanceof Error ? error.message : String(error);
  }
  input.setCustomValidity(message);
  input.setAttribute("aria-invalid", String(Boolean(message)));
  const note = input.parentElement?.querySelector<HTMLElement>(".loot-error");
  if (note) {
    note.textContent = message;
    note.hidden = !message;
  }
}

function filteredLootSuggestions(input: HTMLInputElement, query: string): string[] {
  const row = state.loot[Number(input.dataset.index)];
  if (!row) return [];
  const normalized = normalizeName(query);
  return lootItemsForRow(row)
    .filter(item => item.includes(normalized))
    .sort((a, b) => Number(b === normalized) - Number(a === normalized) ||
      Number(b.startsWith(normalized)) - Number(a.startsWith(normalized)));
}

function ensureLootAutocompleteMenu(): HTMLDivElement {
  if (!lootAutocompleteMenu) {
    lootAutocompleteMenu = document.createElement("div");
    lootAutocompleteMenu.className = "loot-autocomplete-menu";
    document.body.append(lootAutocompleteMenu);
  }
  return lootAutocompleteMenu;
}

function hideLootAutocomplete(): void {
  if (lootAutocompleteMenu) {
    lootAutocompleteMenu.hidden = true;
    lootAutocompleteMenu.innerHTML = "";
  }
  activeLootAutocompleteInput = null;
  activeLootAutocompleteItems = [];
}

function positionLootAutocomplete(input: HTMLInputElement, menu: HTMLDivElement): void {
  const rect = input.getBoundingClientRect();
  const width = Math.min(window.innerWidth - 16, Math.max(300, rect.width));
  const below = window.innerHeight - rect.bottom - 12;
  const above = rect.top - 12;
  const openAbove = below < 180 && above > below;
  menu.style.left = `${Math.max(8, Math.min(rect.left, window.innerWidth - width - 8))}px`;
  menu.style.top = openAbove ? "auto" : `${rect.bottom + 4}px`;
  menu.style.bottom = openAbove ? `${window.innerHeight - rect.top + 4}px` : "auto";
  menu.style.width = `${width}px`;
  menu.style.maxHeight = `${Math.min(260, openAbove ? above : below)}px`;
}

function showLootAutocomplete(input: HTMLInputElement): void {
  const token = lootTokenForInput(input);
  const items = filteredLootSuggestions(input, token.name);
  if (items.length === 0) {
    hideLootAutocomplete();
    return;
  }
  activeLootAutocompleteInput = input;
  activeLootAutocompleteItems = items;
  const menu = ensureLootAutocompleteMenu();
  menu.innerHTML = items
    .map((item) => `
      <button class="loot-autocomplete-option" type="button" data-loot-suggestion="${escapeHtml(item)}">
        <span>${escapeHtml(lootLabel(item))}</span>
        <small>${escapeHtml(`${item}:${token.count || "1"}`)}</small>
      </button>
    `)
    .join("");
  positionLootAutocomplete(input, menu);
  menu.hidden = false;
}

function applyLootAutocompleteSuggestion(input: HTMLInputElement, item: string): void {
  const token = lootTokenForInput(input);
  const replacement = `${token.leading}${item}:${token.count || "1"}`;
  input.value = `${input.value.slice(0, token.start)}${replacement}${input.value.slice(token.end)}`;
  const cursor = token.start + replacement.length;
  input.setSelectionRange(cursor, cursor);
  updateCollection(input);
  validateLootInput(input);
  updateCommandPreview();
  hideLootAutocomplete();
  input.focus();
}

function renderConstraints(): void {
  const anchors = currentConstraintAnchors();
  const modern = supportsModernPlacement(state.settings.mcVersion.trim());
  const requiresMixed = modernQueryNeedsMixed();
  $("#constraints-body").innerHTML = state.constraints
    .map((row, index) => {
      const dimension = row.dimension || defaultDimensionForStructure(row.structure);
      const visibleStructures = structuresForDimension(dimension);
      pruneConstraintStructureSettings(row);
      const effectiveStructure = effectiveStructureForConstraint(row);
      const requiresStrict = structureRequiresStrict(effectiveStructure);
      if (ringModesAvailable()) {
        row.mode = state.settings.scanMode;
      } else if (requiresMixed) {
        row.mode = "mixed";
      } else if (requiresStrict) {
        row.mode = "strict";
      }
      const settingsCount = selectedStructureSettingCount(row);
      const settingsTitle =
        settingsCount > 0
          ? `Additional settings: ${selectedStructureSettingLabels(row).join(", ")}`
          : "Additional settings";
      return `
        <div class="grid-row constraint-row">
          <input data-collection="constraints" data-index="${index}" data-field="id" value="${escapeHtml(row.id)}" />
          ${dropdownControl(
            visibleStructures,
            row.structure,
            { "data-collection": "constraints", "data-index": String(index), "data-field": "structure" },
            { "data-searchable": "true", "data-search-placeholder": `Search ${dimension} structures` }
          )}
          ${dropdownControl(dimensions, dimension, { "data-collection": "constraints", "data-index": String(index), "data-field": "dimension" })}
          ${dropdownControl(anchors, row.anchor, { "data-collection": "constraints", "data-index": String(index), "data-field": "anchor" })}
          <input data-collection="constraints" data-index="${index}" data-field="radius" value="${escapeHtml(row.radius)}" />
          ${dropdownControl(
            ringModesAvailable() ? ["placement", "mixed", "strict"] : requiresMixed ? ["mixed"] : requiresStrict ? ["strict"] : modern ? ["placement", "mixed"] : ["strict", "placement", "mixed"],
            requiresStrict ? "strict" : row.mode,
            { "data-collection": "constraints", "data-index": String(index), "data-field": "mode" }
          )}
          <button class="icon-button row-action" data-action="remove-constraint" data-index="${index}" title="Remove constraint"><i data-lucide="trash-2"></i></button>
          <button class="icon-button row-action constraint-settings-button${settingsCount > 0 ? " active" : ""}" data-action="open-constraint-settings" data-index="${index}" ${structureSettingsDefinitionFor(row.structure) ? "" : "disabled"} title="${structureSettingsDefinitionFor(row.structure) ? escapeHtml(settingsTitle) : "No additional settings"}"><i data-lucide="settings"></i></button>
          ${ruleEditor(row,index)}
          ${settingsCount ? '<div class="selected-settings">' + escapeHtml(selectedStructureSettingLabels(row).join(" · ")) + '</div>' : ""}
        </div>
      `;
    })
    .join("");
  syncScanControls();
}

function openHeights(): void {
  const rows = state.constraints;
  const dialog = document.createElement("dialog");
  dialog.className = "settings-backdrop height-dialog";
  dialog.setAttribute("aria-label", "Structure heights");
  const name = (row: ConstraintRow, index: number) =>
    escapeHtml(`${row.id.trim() || "c" + (index + 1)} · ${row.structure.replaceAll("_", " ")}`);
  dialog.innerHTML = `
    <form class="settings-dialog">
      <header class="settings-dialog-header">
        <div class="settings-dialog-title"><strong>Structure heights</strong></div>
        <button type="button" class="icon-button" aria-label="Close" data-dismiss><i data-lucide="x"></i></button>
      </header>
      <div class="settings-dialog-body">
        <p>Blank Y allows any height. A tolerance of 0 requires the same Y as the reference.</p>
        <div class="height-grid">
          <strong>Structure</strong><strong>Terrain</strong><strong>Exact Y</strong><strong>Level with</strong><strong>± blocks</strong>
          ${rows.map((row, i) => `
            <div class="height-name">${name(row, i)}<small>${escapeHtml(row.dimension)}</small></div>
            <div class="cover-options" role="radiogroup" aria-label="Terrain for ${name(row,i)}">
              ${(["", "surface", "cave"] as const).map((value,k) => `<label>
                <input type="radio" name="cover-${i}" value="${value}" ${(row.cover ?? "")===value?"checked":""}>
                <span>${["Any","Surface","Cave"][k]}</span>
              </label>`).join("")}
            </div>
            <input aria-label="Exact Y for ${name(row,i)}" data-y="${i}" type="number" step="1" min="-64" max="319" placeholder="Any" value="${row.targetY ?? ""}">
            <select aria-label="Level ${name(row,i)} with" data-level="${i}">
              <option value="">Independent</option>
              ${rows.map((other,j) => i === j ? "" : `<option value="${j}" ${row.levelIndex === j ? "selected" : ""}>${name(other,j)}</option>`).join("")}
            </select>
            <input aria-label="Tolerance for ${name(row,i)}" data-delta="${i}" type="number" step="1" min="0" max="383" required value="${row.levelTolerance ?? 0}" ${row.levelIndex === undefined ? "disabled" : ""}>
          `).join("")}
        </div>
        <p>Surface has no solid terrain above. Cave needs a natural roof and air at the point or one block above.</p>
        ${rows.length === 1 ? "<p>Add a second structure to compare heights.</p>" : ""}
      </div>
      <footer class="settings-dialog-footer">
        <button type="button" class="black-button small" data-reset>Clear all</button>
        <button type="button" class="black-button small" data-dismiss>Cancel</button>
        <button type="submit" class="black-button small primary">Apply heights</button>
      </footer>
    </form>`;
  const inputs = rows.map((_, i) => ({
    cover: dialog.querySelectorAll<HTMLInputElement>(`[name="cover-${i}"]`),
    y: dialog.querySelector<HTMLInputElement>(`[data-y="${i}"]`)!,
    level: dialog.querySelector<HTMLSelectElement>(`[data-level="${i}"]`)!,
    delta: dialog.querySelector<HTMLInputElement>(`[data-delta="${i}"]`)!
  }));
  for (const {level, delta} of inputs) {
    level.disabled = rows.length < 2;
    level.onchange = () => { delta.disabled = level.value === ""; };
  }
  dialog.querySelectorAll("[data-dismiss]").forEach(b => b.addEventListener("click", () => dialog.close()));
  dialog.querySelector("[data-reset]")!.addEventListener("click", () => {
    for (const {y, level, delta, cover} of inputs) {
      cover[0].checked = true;
      y.value = level.value = "";
      delta.value = "0";
      delta.disabled = true;
    }
  });
  dialog.onsubmit = event => {
    event.preventDefault();
    inputs.forEach(({y, level, delta, cover}, i) => {
      rows[i].cover = cover[1].checked ? "surface" : cover[2].checked ? "cave" : undefined;
      rows[i].targetY = y.value === "" ? undefined : y.valueAsNumber;
      rows[i].levelIndex = level.value === "" ? undefined : Number(level.value);
      rows[i].levelTolerance = delta.disabled ? undefined : delta.valueAsNumber;
    });
    if (modernQueryNeedsMixed()) {
      state.settings.scanMode = "mixed";
      for (const row of rows) row.mode = "mixed";
    }
    dialog.close();
    renderAll();
  };
  dialog.onclick = event => { if (event.target === dialog) dialog.close(); };
  dialog.onclose = () => dialog.remove();
  document.body.append(dialog);
  dialog.showModal();
  refreshIcons();
}

function closeConstraintSettingsDialog(): void {
  const index = state.activeConstraintSettingsIndex;
  state.activeConstraintSettingsIndex = null;
  document.querySelector<HTMLDialogElement>("[data-constraint-settings-backdrop]")?.remove();
  document.querySelector<HTMLButtonElement>('.constraint-settings-button[data-index="' + index + '"]')?.focus();
}

function renderConstraintSettingsDialog(index: number): void {
  const row = state.constraints[index];
  if (!row) {
    closeConstraintSettingsDialog();
    return;
  }
  state.activeConstraintSettingsIndex = index;
  pruneConstraintStructureSettings(row);
  const def = structureSettingsDefinitionFor(row.structure);
  const settings = settingsForConstraint(row);
  const title = def?.title ?? "Structure settings";
  const subtitle = `${row.id.trim() || `constraint ${index + 1}`} - ${row.structure || "structure"}`;
  const body = def
    ? (def.family === "stronghold" ? `<p class="settings-group-title">Leave counts empty to accept any number. ${escapeHtml(ringModeNote())}</p>` : "") + def.groups
        .map((group) => {
          const selected = new Set(settings[group.id] ?? []);
          const options = group.options
            .map((option) => `
              <label class="settings-option${option.disabled ? " disabled" : ""}" title="${escapeHtml(option.note ?? option.label)}">
                <input
                  type="checkbox"
                  data-structure-setting="true"
                  data-index="${index}"
                  data-group="${escapeHtml(group.id)}"
                  data-value="${escapeHtml(option.id)}"
                  ${option.disabled ? "disabled" : ""}
                  ${selected.has(option.id) ? "checked" : ""}
                />
                <span>${escapeHtml(option.label)}${option.disabled ? `<small>${escapeHtml(option.note ?? "not available")}</small>` : ""}</span>
              </label>
            `)
            .join("");
          return `
            <section class="settings-group" role="group" aria-label="${escapeHtml(group.label)}">
              <div class="settings-group-title">${escapeHtml(group.label)}</div>
              <div class="settings-option-grid">${options}</div>
            </section>
          `;
        })
        .join("")
    : `<div class="settings-empty">No extra settings are available for ${escapeHtml(row.structure || "this structure")} yet.</div>`;

  document.querySelector<HTMLElement>("[data-constraint-settings-backdrop]")?.remove();
  const host = document.createElement("dialog");
  host.setAttribute("aria-label", title);
  host.addEventListener("cancel", (event) => {
    event.preventDefault();
    closeConstraintSettingsDialog();
  });
  host.className = "settings-backdrop";
  host.dataset.constraintSettingsBackdrop = "true";
  host.innerHTML = `
    <section class="settings-dialog">
      <header class="settings-dialog-header">
        <div class="settings-dialog-title">
          <strong>${escapeHtml(title)}</strong>
          <span>${escapeHtml(subtitle)}</span>
        </div>
        <button class="icon-button" data-action="close-constraint-settings" title="Close"><i data-lucide="x"></i></button>
      </header>
      <div class="settings-dialog-body">${body}</div>
      <footer class="settings-dialog-footer">
        <button class="black-button small" data-action="clear-constraint-settings" data-index="${index}">Clear</button>
        <button class="black-button small primary" data-action="close-constraint-settings">Done</button>
      </footer>
    </section>
  `;
  document.body.append(host);
  host.showModal();
  refreshIcons();
}

function renderBiomes(): void {
  $("#biomes-body").innerHTML = state.biomes
    .map((row, index) => `
      <div class="grid-row biome-row">
        <input data-collection="biomes" data-index="${index}" data-field="point" title="origin, spawn, fixed:x,z or constraint:id" value="${escapeHtml(row.point)}" />
        ${dropdownControl(dimensions, row.dimension || "overworld", { "data-collection": "biomes", "data-index": String(index), "data-field": "dimension" })}
        <input data-collection="biomes" data-index="${index}" data-field="y" value="${escapeHtml(row.y)}" />
        <input data-collection="biomes" data-index="${index}" data-field="radius" value="${escapeHtml(row.radius)}" />
        <input data-collection="biomes" data-index="${index}" data-field="allowed" value="${escapeHtml(row.allowed)}" placeholder="plains,soul_sand_valley,end_highlands" />
        <button class="icon-button row-action" data-action="remove-biome" data-index="${index}" title="Remove biome filter"><i data-lucide="trash-2"></i></button>
      </div>
    `)
    .join("");
}

function lootCounts(row: LootRow): string {
  const available=lootItemsForRow(row);
  if (!available.length) return "";
  let req:Record<string,number>={};
  if (row.required.trim()) {
    try { req=parseLootRequirements(row.required); } catch { return ""; }
  }
  return `<span>Minimum loot</span>${Object.entries(req).map(([name,n])=>
    `<label>${escapeHtml(lootLabel(name))}<input type="number" min="1" step="1" data-count="${escapeHtml(name)}" value="${n}">
    <button class="icon-button" data-delete-item="${escapeHtml(name)}" aria-label="Remove ${escapeHtml(name)}">&times;</button></label>`
  ).join("")}<select aria-label="Add required item" data-add-item><option value="">+ Add item</option>
    ${available.filter(item=>!(item in req)).sort().map(item=>`<option value="${escapeHtml(item)}">${escapeHtml(lootLabel(item))}</option>`).join("")}</select>`;
}
function editCounts(el: HTMLElement) {
  const host=el.closest<HTMLElement>("[data-loot-counts]");
  if (!host) return;
  const i=Number(host.dataset.lootCounts);
  const row=state.loot[i];
  const req=row.required.trim()?parseLootRequirements(row.required):Object.create(null);
  if (el.dataset.deleteItem) delete req[el.dataset.deleteItem];
  if (el instanceof HTMLSelectElement && el.value) req[el.value]=1;
  if (el instanceof HTMLInputElement && el.dataset.count) {
    if (!el.validity.valid || !el.value) { el.value=String(req[el.dataset.count]); return; }
    req[el.dataset.count]=el.valueAsNumber;
  }
  row.required=Object.entries(req).map(([name,n])=>name+":"+n).join(", ");
  const input=$<HTMLInputElement>('[data-loot-autocomplete][data-index="'+i+'"]');
  input.value=row.required;
  validateLootInput(input);
  if (!(el instanceof HTMLInputElement)) host.innerHTML=lootCounts(row);
  updateCommandPreview();
}
document.addEventListener("change",e=>{
  if (e.target instanceof HTMLElement && e.target.matches("[data-add-item],[data-count]")) editCounts(e.target);
});
document.addEventListener("click",e=>{
  if (e.target instanceof HTMLElement && e.target.matches("[data-delete-item]")) editCounts(e.target);
});

function renderLoot(): void {
  hideLootAutocomplete();
  const constraintIds = lootTargets().map(row => row.id.trim());
  const add = $<HTMLButtonElement>('[data-action="add-loot"]');
  add.disabled = !constraintIds.length;
  add.title = add.disabled ? "Add a structure with supported chest loot for this version first." : "";
  $("#loot-body").innerHTML = state.loot
    .map((row, index) => {
      const source = lootSourceFor(constraintRowById(row.constraint), state.settings.mcVersion);
      const sourceOptions = lootSourceOptions(source);
      const selectedSource = sourceOptions.includes(row.source) ? row.source : "auto";
      row.source = selectedSource;
      const example = lootItemsForRow(row).slice(0, 2).map(item => item + ":1").join(", ");
      return `
        <div class="grid-row loot-row">
          ${dropdownControl(
            constraintIds,
            row.constraint,
            { "data-collection": "loot", "data-index": String(index), "data-field": "constraint" },
            { "data-searchable": "true", "data-search-placeholder": "Search constraints" }
          )}
          ${dropdownControl(
            sourceOptions,
            selectedSource,
            { "data-collection": "loot", "data-index": String(index), "data-field": "source" },
            { "data-searchable": "true", "data-search-placeholder": "Search loot source" }
          )}
          <div class="loot-items">
            <input data-collection="loot" data-index="${index}" data-field="required" data-loot-autocomplete="true" autocomplete="off"
              aria-label="Required loot" aria-describedby="loot-error-${index}" value="${escapeHtml(row.required)}"
              placeholder="${escapeHtml(example || "Select a supported structure")}" ${source ? "" : "disabled"} />
            <small class="loot-error" id="loot-error-${index}" role="status" hidden></small>
          </div>
          <button class="icon-button row-action" data-action="remove-loot" data-index="${index}" title="Remove loot filter"><i data-lucide="trash-2"></i></button>
          ${advanced ? `<div class="loot-counts" data-loot-counts="${index}">${lootCounts(row)}</div>` : ""}
        </div>
      `;
    })
    .join("");
  document.querySelectorAll<HTMLInputElement>("[data-loot-autocomplete]").forEach(validateLootInput);
  const previewSource = state.loot.length === 1 ? constraintRowById(state.loot[0].constraint)?.structure : "";
  $("#loot-preview-tools").hidden = !supportsModernPlacement(state.settings.mcVersion.trim()) || state.constraints.length !== 1 ||
    !["desert_pyramid","buried_treasure","shipwreck"].includes(previewSource ?? "");
}

let previewResults = false;
let scanUpper = 0n;
let scanOutput: Settings["outputMode"] = "lift64";
let scanVersion = "";
let targetDialog: HTMLDialogElement | undefined;
const targetCache = new Map<string, SeedTarget[]>();

function worldFromRaw(raw: string): string {
  return BigInt.asIntN(64, (scanUpper << 48n) | BigInt(raw)).toString();
}

function targetRow(target: SeedTarget): string {
  const name = target.structure.replaceAll("_", " ").replace(/^./u, v => v.toUpperCase());
  const point = target.point;
  const label = point ? { town_center: "Town center", portal_chest: "Portal chest", treasure_chest: "Treasure chest", first_piece: "First piece center" }[point.kind]
    : "Start position (Y unavailable)";
  const { x, z } = point ?? target;
  const coords = point ? `${x} ${point.y} ${z}` : `${x} ${z}`;
  const copyLabel = point ? "Copy X Y Z" : "Copy chunk start X Z";
  return `<div class="seed-target">
    <div><strong>${escapeHtml(name)}</strong>${target.variant ? `<span class="target-type">${escapeHtml(target.variant)}</span>` : ""}
    <small>${escapeHtml(target.id)} &middot; ${escapeHtml(target.dimension)} &middot; ${label}</small></div>
    <div class="target-coords"><span>X</span> ${x}${point ? ` <span>Y</span> ${point.y}` : ""} <span>Z</span> ${z}</div>
    <button class="icon-button" data-coords="${coords}" title="${copyLabel}" aria-label="${copyLabel}"><i data-lucide="copy"></i></button>
  </div>`;
}

function addMeasurements(body: HTMLElement,targets: SeedTarget[]) {
  const options=targets.map((t,i)=>t.point?`<option value="${i}">${escapeHtml(t.id)} · ${t.point.x}, ${t.point.z}</option>`:"").join("");
  if (!options) return;
  body.insertAdjacentHTML("afterbegin",`<label class="measure">Measure from <select><option value="-1">Origin</option>${options}</select></label>`);
  const select=body.querySelector<HTMLSelectElement>(".measure select")!;
  function measure(){
    const ref=targets[Number(select.value)];
    body.querySelectorAll<HTMLElement>(".seed-target").forEach((el,i)=>{
      el.querySelector(".measurement")?.remove();
      const t=targets[i], p=t.point;
      if (!p || t===ref) return;
      const b=ref?.point??{x:0,y:0,z:0};
      const scaled=ref && ref.dimension!==t.dimension;
      if (scaled && (t.dimension==="end" || ref.dimension==="end")) return;
      const aScale=scaled && t.dimension==="nether"?8:1;
      const bScale=scaled && ref.dimension==="nether"?8:1;
      const x=p.x*aScale-b.x*bScale, z=p.z*aScale-b.z*bScale, y=p.y-b.y;
      const dir=x||z?directions[(Math.round(Math.atan2(x,-z)*4/Math.PI)+8)%8]:"";
      const horizontal = Math.hypot(x,z).toFixed(1);
      const bearing = dir ? ` ${dir}` : "";
      const text = scaled ? `8:1 · ${horizontal} Overworld blocks${bearing}` :
        `${horizontal} blocks${bearing} · 3D ${Math.hypot(x,y,z).toFixed(1)}`;
      el.insertAdjacentHTML("beforeend",`<small class="measurement">${text}</small>`);
    });
  }
  select.onchange=measure;
  measure();
}

async function inspectSeed(seed: SeedResult): Promise<void> {
  if (targetDialog?.open) return;
  const host = document.createElement("dialog");
  targetDialog = host;
  host.className = "settings-backdrop seed-inspector";
  host.setAttribute("aria-label", "Structure coordinates");
  const stage = seed.stage === "placement" ? "Placement candidates" : "Matching structures";
  host.innerHTML = `<section class="settings-dialog">
    <header class="settings-dialog-header">
      <div class="settings-dialog-title"><strong>${stage}</strong>
      <span>Seed ${escapeHtml(seed.world)} · Minecraft ${escapeHtml(scanVersion)}</span></div>
      <button class="icon-button" title="Close" aria-label="Close"><i data-lucide="x"></i></button>
    </header>
    <div class="settings-dialog-body" role="status">Finding structure coordinates…</div>
    <footer class="settings-dialog-footer">${seed.stage === "placement" ? "Placement alone does not confirm generation." : "Coordinates are block positions. Search distances use start chunks."}</footer>
  </section>`;
  host.addEventListener("close", () => {
    host.remove();
    if (targetDialog === host) targetDialog = undefined;
  });
  host.addEventListener("click", async event => {
    const button = (event.target as Element).closest("button");
    if (event.target === host || (button && !button.dataset.coords)) host.close();
    if (button?.dataset.coords) {
      const copied = await copyText(button.dataset.coords);
      host.querySelector("footer")!.textContent = copied ? "Copied " + button.dataset.coords : "Copy failed";
    }
  });
  const body = host.querySelector<HTMLElement>(".settings-dialog-body")!;
  document.body.append(host);
  host.showModal();
  refreshIcons();
  try {
    const targets = targetCache.get(seed.id) ?? await window.helixSeed.inspectSeed(seed.world, seed.stage === "placement");
    if (!host.open) return;
    if (targetCache.size >= 32) targetCache.delete(targetCache.keys().next().value!);
    targetCache.set(seed.id, targets);
    body.innerHTML = targets.map(targetRow).join("");
    if (advanced && seed.stage!=="placement") addMeasurements(body,targets);
    if (supportsModernPlacement(scanVersion)) enableAreas(host,seed.world,scanVersion,targets,seed.stage==="placement");
    refreshIcons();
  } catch (error) {
    body.textContent = error instanceof Error ? error.message : String(error);
  }
}

function inspectResult(event: MouseEvent | KeyboardEvent): void {
  const pill = (event.target as Element).closest<HTMLElement>("[data-result-id]");
  if (!pill) return;
  event.preventDefault();
  const result = state.foundSeeds.find(seed => seed.id === pill.dataset.resultId);
  if (result) void inspectSeed(result);
}

document.addEventListener("mousedown", event => {
  if (event.button === 1 && (event.target as Element).closest("[data-result-id]")) event.preventDefault();
});
document.addEventListener("auxclick", event => {
  if (event.button === 1) inspectResult(event);
});
document.addEventListener("keydown", event => {
  if (event.shiftKey && event.key === "Enter") inspectResult(event);
});

function parseSeedPayload(payload: string): SeedResult {
  const text = payload.trim();
  const stageMatch = text.match(/\bstage=(placement|strict|verified|preview)\b/iu);
  const stageToken = stageMatch?.[1]?.toLowerCase();
  const stage =
    stageToken === "placement"
      ? "placement"
      : stageToken === "strict" || stageToken === "verified" || stageToken === "preview"
        ? "strict"
        : state.activeScanMode === "placement" || state.activeScanMode === "strict"
          ? state.activeScanMode
          : undefined;
  const stageDetail = stage === "placement" ? "Placement" :
    stage === "strict" ? (previewResults ? "Prediction" : "Verified") : undefined;
  const labeledValues = [...text.matchAll(/\b(raw|lift64|world64)=(-?\d+)\b/gu)];
  if (labeledValues.length > 0) {
    const byLabel = new Map(labeledValues.map((match) => [match[1], match[2]]));
    const preferred =
      scanOutput === "lift64"
        ? byLabel.get("lift64")
        : scanOutput === "world64"
          ? byLabel.get("world64") ?? byLabel.get("lift64")
          : byLabel.get("raw") ?? byLabel.get("world64") ?? byLabel.get("lift64");
    const copy = preferred ?? labeledValues[0][2];
    const alternates = labeledValues
      .map((match) => match[2])
      .filter((value, index, values) => value !== copy && values.indexOf(value) === index);
    const detailParts = [
      stageDetail,
      alternates.length > 0 ? `also ${alternates.join(" / ")}` : undefined
    ].filter((part): part is string => Boolean(part));
    return {
      world: byLabel.get("lift64") ?? byLabel.get("world64") ?? worldFromRaw(copy),
      id: stage ? `${stage}:${copy}` : copy,
      display: copy,
      copy,
      detail: detailParts.length > 0 ? detailParts.join(" | ") : undefined,
      stage
    };
  }

  const numericSeed = text.match(/-?\d+/u)?.[0] ?? text;
  return {
    world: scanOutput === "raw" ? worldFromRaw(numericSeed) : numericSeed,
    id: stage ? `${stage}:${numericSeed}` : numericSeed,
    display: numericSeed,
    copy: numericSeed,
    detail: stageDetail,
    stage
  };
}

let displayLimit = 0;
let savingMatches = false;
const streamedSeedIds = new Set<string>();
let seedRenderFrame = 0;

// The scanner can return both lists in a single frame. Update the DOM
// once per frame while streaming, and flush the last rows on completion.
function flushSeedRows(): void {
  if (!seedRenderFrame) return;
  cancelAnimationFrame(seedRenderFrame);
  seedRenderFrame = 0;
  renderSeeds();
}

function renderSeeds(): void {
  const list = $("#found-list");
  const filter = state.resultStageFilter;
  const filteredSeeds =
    filter === "all" ? state.foundSeeds : state.foundSeeds.filter((seed) => seed.stage === filter);
  const placementCount = state.foundSeeds.filter((seed) => seed.stage === "placement").length;
  const strictCount = state.foundSeeds.filter((seed) => seed.stage === "strict").length;
  const countLabel = $("#found-filter-count");
  countLabel.textContent = filter === "all" ? formatNumber(state.foundSeeds.length) :
    `${formatNumber(filteredSeeds.length)} / ${formatNumber(state.foundSeeds.length)}`;
  const resultType = previewResults ? "predictions" : "verified seeds";
  countLabel.title = `${formatNumber(placementCount)} placement, ${formatNumber(strictCount)} ${resultType}`;
  document.querySelectorAll<HTMLButtonElement>("[data-result-filter]").forEach((button) => {
    const selected = button.dataset.resultFilter === filter;
    button.classList.toggle("active", selected);
    button.setAttribute("aria-pressed", String(selected));
  });
  if (state.foundSeeds.length === 0) {
    list.innerHTML = `<div class="empty-state">No seeds yet</div>`;
    return;
  }
  if (filteredSeeds.length === 0) {
    const label = filter === "placement" ? "placement seeds" : resultType;
    list.innerHTML = `<div class="empty-state">No ${label}</div>`;
    return;
  }
  list.innerHTML = filteredSeeds
    .map(
      (seed) => `
        <button class="seed-pill${seed.stage ? ` stage-${seed.stage}` : ""}" data-seed="${escapeHtml(seed.copy)}" data-result-id="${escapeHtml(seed.id)}" title="Click to copy. Middle-click or Shift+Enter ${previewResults ? "to verify in Minecraft" : "for coordinates"}">
          <img class="seed-pill-icon" src="${seedIconUrl}" alt="" />
          <span class="seed-main">${escapeHtml(seed.display)}</span>
          ${seed.detail ? `<small>${escapeHtml(seed.detail)}</small>` : ""}
        </button>
      `
    )
    .join("");
}

function refreshIcons(): void {
  createIcons({ icons: iconSet });
}

function renderAll(): void {
  syncControlsFromState();
  renderConstraints();
  renderBiomes();
  renderLoot();
  renderSeeds();
  updateCommandPreview();
  refreshIcons();
  syncDropdowns();
}

function setActiveTab(tabName: string): void {
  document.querySelectorAll<HTMLElement>("[data-tab-target]").forEach((button) => {
    const active = button.dataset.tabTarget === tabName;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", active ? "true" : "false");
  });
  document.querySelectorAll<HTMLElement>("[data-tab-panel]").forEach((panel) => {
    panel.classList.toggle("active", panel.dataset.tabPanel === tabName);
  });
  if (tabName === "results" && window.matchMedia("(max-width: 800px)").matches) {
    window.scrollTo(0, 0);
  }
  if (tabName === "telemetry") {
    telemetryChart?.requestDraw();
  }
}

let terminalFrame = 0;
let pendingLines: string[] = [];

function flushTerminal(): void {
  if (!terminalFrame) return;
  cancelAnimationFrame(terminalFrame);
  terminalFrame = 0;
  const output = $("#terminal-output");
  output.append(pendingLines.join("\n") + "\n");
  pendingLines = [];
  output.scrollTop = output.scrollHeight;
}

function appendOutput(line: string): void {
  pendingLines.push(line);
  if (!terminalFrame) terminalFrame = requestAnimationFrame(flushTerminal);
}

function showError(message: string): void {
  appendOutput(`[ui] ${message}`);
  const alert = $("#action-error");
  alert.textContent = message;
  alert.hidden = false;
}

function clearOutput(): void {
  cancelAnimationFrame(terminalFrame);
  terminalFrame = 0;
  pendingLines = [];
  $("#terminal-output").textContent = "";
  $("#action-error").hidden = true;
  targetDialog?.close();
  targetCache.clear();
  state.foundSeeds = [];
  streamedSeedIds.clear();
  cancelAnimationFrame(seedRenderFrame);
  seedRenderFrame = 0;
  renderSeeds();
  telemetryStore.reset();
  resetRejectAccumulator();
  applyProgress({});
}

function formatNumber(value: unknown): string {
  const n = Number(value ?? 0);
  return Number.isFinite(n) ? n.toLocaleString() : "0";
}

function formatRate(value: unknown): string {
  const n = Number(value ?? 0);
  return n < 1 ? "<1 seed/sec" : `${Math.round(n).toLocaleString()} seeds/sec`;
}

function formatPercent(value: unknown, digits = 1): string {
  const n = Number(value ?? 0);
  return Number.isFinite(n) ? `${n.toFixed(digits)}%` : "0.0%";
}

function formatCompactNumber(value: number): string {
  if (!Number.isFinite(value) || value <= 0) {
    return "0";
  }
  const units = [
    { suffix: "B", value: 1_000_000_000 },
    { suffix: "M", value: 1_000_000 },
    { suffix: "K", value: 1_000 }
  ];
  for (const unit of units) {
    if (value >= unit.value) {
      const scaled = value / unit.value;
      return `${scaled >= 10 ? scaled.toFixed(0) : scaled.toFixed(1)}${unit.suffix}`;
    }
  }
  return Math.round(value).toLocaleString();
}

function formatTelemetryRate(value: number): string {
  return `${formatCompactNumber(value)} seeds/sec`;
}

function niceCeil(value: number): number {
  if (!Number.isFinite(value) || value <= 0) {
    return 1;
  }
  const exponent = Math.floor(Math.log10(value));
  const magnitude = 10 ** exponent;
  const normalized = value / magnitude;
  const nice = normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 5 ? 5 : 10;
  return nice * magnitude;
}

function setText(selector: string, value: string): void {
  const node = document.querySelector<HTMLElement>(selector);
  if (node) {
    node.textContent = value;
  }
}

function initializeTelemetry(): void {
  const canvas = document.querySelector<HTMLCanvasElement>("#telemetry-rate-chart");
  if (canvas && !telemetryChart) {
    telemetryChart = new LineChart({
      canvas,
      store: telemetryStore,
      formatValue: formatTelemetryRate,
      formatAxis: formatCompactNumber,
      showFps: telemetryFpsVisible
    });
  }

  renderTelemetryLegend(telemetryStore.snapshot());
  updateTelemetryRangeLabel(telemetryStore.snapshot().historyMs);

  telemetryStore.subscribe((snapshot) => {
    updateTelemetryRangeLabel(snapshot.historyMs);
    const stats = snapshot.stats;
    const isMixed = snapshot.meta.fullGpu || state.settings.scanMode === "mixed" || snapshot.meta.route.endsWith("/ mixed");
    const rateStats =
      isMixed && stats.rawPlacementRate ? stats.rawPlacementRate : stats.rate ?? { current: 0, average: 0, peak: 0 };
    const meta = snapshot.meta;
    setText("#telemetry-current-rate", formatTelemetryRate(rateStats.current));
    setText("#telemetry-average-rate", formatTelemetryRate(rateStats.average));
    setText("#telemetry-peak-rate", formatTelemetryRate(rateStats.peak));
    setText("#telemetry-chart-label", formatTelemetryRate(rateStats.current));
    setText("#telemetry-window-label", `${Math.round(snapshot.historyMs / 1000)}s rolling window`);
    setText("#telemetry-processed", formatNumber(meta.processed));
    setText("#telemetry-valid", formatNumber(meta.valid));
    setText("#telemetry-route", meta.route || state.settings.stageAMode);
    const latestValues = snapshot.latest?.values ?? {};
    setText("#telemetry-stage-a-rejects", formatRatePerSecond(latestValues.stageA ?? 0));
    setText("#telemetry-stage-b-rejects", formatRatePerSecond(latestValues.stageB ?? 0));
    setText("#telemetry-biome-rejects", formatRatePerSecond(latestValues.biome ?? 0));
    setText("#telemetry-java-rejects", formatRatePerSecond(latestValues.java ?? 0));
    setText("#telemetry-time-label", meta.fullGpu ? "GPU time" : "Strict / Java time");
    setText("#telemetry-timing", meta.fullGpu ? `${meta.gpuSec.toFixed(3)}s` : `${meta.strictSec.toFixed(3)}s / ${meta.javaSec.toFixed(3)}s`);
    const queueMetric = (value: string) => meta.fullGpu ? "—" : value;
    setText("#telemetry-queue-size", queueMetric(`${formatNumber(latestValues.queueSize ?? 0)} / ${formatNumber(latestValues.queueCapacity ?? 0)}`));
    setText("#telemetry-queue-saturation", queueMetric(`${(latestValues.queueSaturation ?? 0).toFixed(1)}%`));
    setText("#telemetry-cpu-candidates", formatNumber(meta.cpuCandidates));
    setText("#telemetry-strict-workers", formatNumber(snapshot.latest?.values.strictWorkers ?? 0));
    setText("#telemetry-dropped-survivors", formatNumber(snapshot.latest?.values.droppedSurvivors ?? 0));
    setText("#telemetry-output-cap-drops", formatNumber(snapshot.latest?.values.outputCapDrops ?? 0));
    setText("#telemetry-survivor-cap-drops", formatNumber(snapshot.latest?.values.survivorCapDrops ?? 0));
    setText("#telemetry-queue-drops", formatNumber(snapshot.latest?.values.queueDrops ?? 0));
    setText("#telemetry-adaptive-drops", formatNumber(snapshot.latest?.values.adaptiveDrops ?? 0));
    setText("#telemetry-physical-coverage", formatPercent(snapshot.latest?.values.physicalCoverage ?? 100));
    setText("#telemetry-queue-full-events", formatNumber(snapshot.latest?.values.queueFullEvents ?? 0));
    setText("#telemetry-queue-push-wait", `${(snapshot.latest?.values.queuePushWaitMs ?? 0).toFixed(3)}ms`);
    setText("#telemetry-gpu-util", `${(snapshot.latest?.values.gpuUtil ?? 0).toFixed(1)}%`);
    setText("#telemetry-gpu-inflight", queueMetric(`${formatNumber(latestValues.gpuInflight ?? 0)} / ${formatNumber(latestValues.gpuSlots ?? 0)}`));
    setText("#telemetry-placement-batch", formatNumber(snapshot.latest?.values.placementBatchSize ?? 0));
    setText("#telemetry-gpu-kernel-ms", queueMetric(`${(latestValues.gpuBatchKernelMs ?? 0).toFixed(3)}ms`));
    setText("#telemetry-gpu-host-gap-ms", queueMetric(`${(latestValues.gpuHostGapMs ?? 0).toFixed(3)}ms`));
    setText("#telemetry-gpu-fill", queueMetric(`${(latestValues.gpuPipelineFill ?? 0).toFixed(1)}%`));
    const scanLed = document.querySelector("#telemetry-scan-led");
    scanLed?.classList.toggle("active", snapshot.running && !snapshot.paused);
    const gpuLed = document.querySelector("#telemetry-gpu-led");
    const gpuActive = snapshot.running && (meta.route.includes("gpu") || state.settings.stageAMode !== "gpu-off");
    gpuLed?.classList.toggle("active", gpuActive);
    const pauseIcon = document.querySelector<HTMLElement>('[data-action="toggle-telemetry"]');
    pauseIcon?.classList.toggle("active", snapshot.paused);
    pauseIcon?.setAttribute("title", snapshot.paused ? "Resume telemetry" : "Pause telemetry");
    renderTelemetryLegend(snapshot);
  });
}

function updateTelemetryRangeLabel(historyMs: number): void {
  const seconds = Math.round(historyMs / 1000);
  setText("#telemetry-range-label", `${seconds}s`);
  const range = document.querySelector<HTMLInputElement>("#telemetry-history");
  if (range && range.type === "range" && range.value !== String(historyMs)) {
    range.value = String(historyMs);
  }
}

function renderTelemetryLegend(snapshot: TelemetrySnapshot): void {
  const host = document.querySelector<HTMLElement>("#telemetry-legend");
  if (!host) {
    return;
  }
  const stats = snapshot.stats;
  const items = snapshot.series
    .map((series) => {
      const stat = stats[series.key];
      const value = formatTelemetryValue(series, stat?.current ?? 0);
      const active = series.visible ? "active" : "";
      return `<button type="button" class="telemetry-series ${active}" data-series="${escapeHtml(series.key)}" title="Toggle ${escapeHtml(series.label)}">
        <span class="telemetry-series-dot" style="background:${escapeHtml(series.color)}"></span>
        <span class="telemetry-series-label">${escapeHtml(series.label)}</span>
        <span class="telemetry-series-value">${escapeHtml(value)}</span>
      </button>`;
    })
    .join("");
  host.innerHTML = items;
}

function formatTelemetryValue(series: SeriesDefinition, value: number): string {
  if (series.unit === "seeds/sec") {
    return formatTelemetryRate(value);
  }
  if (series.unit === "percent") {
    return `${value.toFixed(1)}%`;
  }
  if (series.unit === "ms") {
    return `${value.toFixed(3)}ms`;
  }
  if (series.unit === "count") {
    return formatNumber(value);
  }
  return formatRatePerSecond(value);
}

function formatRatePerSecond(value: number): string {
  return `${formatCompactNumber(value)} /s`;
}

function exportTelemetrySnapshot(): void {
  const snapshot = telemetryStore.snapshot();
  const stats = snapshot.stats;
  const exportData = {
    exported_at: new Date().toISOString(),
    history_ms: snapshot.historyMs,
    paused: snapshot.paused,
    running: snapshot.running,
    series: snapshot.series.map((series) => ({
      key: series.key,
      label: series.label,
      unit: series.unit ?? null,
      visible: series.visible,
      current: stats[series.key]?.current ?? 0,
      average: stats[series.key]?.average ?? 0,
      peak: stats[series.key]?.peak ?? 0
    })),
    meta: snapshot.meta,
    samples: snapshot.samples.map((sample) => ({
      age_ms: Math.round(performance.now() - sample.t),
      ...sample.values,
      route: sample.meta.route,
      processed: sample.meta.processed,
      valid: sample.meta.valid,
      cpu_candidates: sample.meta.cpuCandidates,
      gpu_sec: sample.meta.gpuSec,
      strict_sec: sample.meta.strictSec,
      java_sec: sample.meta.javaSec
    }))
  };
  void copyText(JSON.stringify(exportData, null, 2));
  $("#run-status").textContent = "Telemetry snapshot copied";
}

function applyProgress(payload: ScannerProgress): void {
  const processed = Number(payload.completed_seeds ?? payload.processed ?? 0);
  const total = Number(payload.total ?? 0);
  const pct = total > 0 ? Math.min(100, 100 * processed / total) : 0;
  const rawPlacementRate = nonNegativeNumber(payload.raw_placement_seeds_per_sec ?? payload.placement_rate_sps ?? payload.rate_sps);
  const placementSurvivorRate = nonNegativeNumber(payload.placement_survivors_per_sec);
  const strictConsumedRate = nonNegativeNumber(payload.strict_consumed_per_sec ?? payload.strict_rate_sps);
  const verifiedRate = nonNegativeNumber(payload.strict_verified_per_sec);
  const queueDepth = nonNegativeNumber(payload.queue_depth ?? payload.queue_size);
  const gpuInflight = nonNegativeNumber(payload.gpu_inflight_batches);
  const gpuSlots = nonNegativeNumber(payload.gpu_async_slots_available);
  const gpuFill = nonNegativeNumber(payload.gpu_pipeline_fill_percent);
  const cpuCandidates = nonNegativeNumber(payload.cpu_candidate_inputs ?? payload.stage_a5_survivors ?? 0);
  const isMixed = (payload.scan_mode ?? state.settings.scanMode) === "mixed";
  const fullGpu = payload.gpu_pipeline === "full";
  const mixedRoute = payload.route_reason === "cuda_stronghold_rings" ? (payload.scan_mode === "placement" ? "Placement / GPU rings" : "Mixed / GPU rings") :
    payload.route_reason === "mixed_wide_grid" ? "Mixed / wide grid" : "";
  const logicalSeeds = nonNegativeNumber(payload.logical_seeds_requested ?? payload.total);
  const physicalSeeds = nonNegativeNumber(payload.physical_seeds_checked ?? payload.placement_physical_seeds ?? payload.processed);
  const physicalCoverage = logicalSeeds > 0 ? Math.min(100, (physicalSeeds / logicalSeeds) * 100) : 100;
  const outputCapDrops = nonNegativeNumber(payload.output_cap_drops);
  const survivorCapDrops = nonNegativeNumber(payload.survivor_cap_drops);
  const queueDrops = nonNegativeNumber(payload.queue_drops);
  const adaptiveDrops = nonNegativeNumber(payload.adaptive_drops);
  const ledgerLoss = outputCapDrops + survivorCapDrops + queueDrops + adaptiveDrops;
  const laneLabel = String(payload.scan_lane ?? "lossless");
  const laneStatus = payload.lossless_required && !payload.lossless_ok ? `${laneLabel} blocked` : laneLabel;
  $("#progress-fill").style.width = `${pct}%`;
  $("#scan-progress").setAttribute("aria-valuenow", String(pct));
  $("#run-status").textContent = state.running ? `${state.paused ? "Paused" : "Running"} ${pct.toFixed(2)}%` : "Idle";
  if (state.running && !state.paused && isMixed && !payload.done &&
      total > 0 && payload.processed === total && processed < total) {
    $("#run-status").textContent = `Validating · ${formatNumber(total - processed)} left`;
  }
  // Placement and validation overlap. A zero placement delta is normal
  // while a worker finishes its batch, so use completed work for the headline.
  const average = nonNegativeNumber(payload.average_rate_sps ?? payload.rate_sps);
  $("#progress-rate").textContent = average > 0 ? formatRate(average) + " avg"
    : state.running && total > 0 ? "Starting…" : "-- seeds/sec";
  $("#metric-processed").textContent = `${formatNumber(processed)} / ${formatNumber(total)}`;
  $("#metric-survivors").textContent = formatNumber(payload.stage_a_survivors ?? payload.gpu_hits ?? 0);
  $("#metric-cpu-candidates").textContent = formatNumber(cpuCandidates);
  $("#metric-valid").textContent = formatNumber(payload.cpu_hits ?? 0);
  const rangeStart = $("#result-range-start");
  rangeStart.hidden = !payload.range_start || !supportsModernPlacement(payload.mc_version_token);
  rangeStart.textContent = rangeStart.hidden ? "" : `Start seed ${payload.range_start}`;
  const limitNote = $("#result-limit-note");
  const matches = nonNegativeNumber(payload.cpu_hits);
  limitNote.hidden = !displayLimit || matches <= displayLimit;
  limitNote.textContent = limitNote.hidden ? "" :
    `${formatNumber(matches)} ${previewResults ? "predictions" : "matches"} · Display limit ${formatNumber(displayLimit)} per stage. ` +
    (previewResults ? "Raise Max print to show more." :
      savingMatches ? "All saved to Verified TXT." : "Rerun with the same seed and Verified TXT to save all.");
  $("#metric-java").textContent = formatNumber(payload.java_worldgen_rejected ?? 0);
  const generation = isMixed && supportsModernPlacement(payload.mc_version_token);
  setText("#metric-reject-label", generation ? "Generation rejects" : "Java rejects");
  setText("#telemetry-reject-label", generation ? "Generation rejects" : "Java rejects");
  $("#metric-placement-rate").textContent = formatNumber(Math.round(rawPlacementRate));
  $("#metric-strict-rate").textContent = formatNumber(Math.round(strictConsumedRate));
  $("#metric-verified-rate").textContent = formatNumber(Math.round(verifiedRate));
  $("#metric-queue").textContent = fullGpu ? "—" : `${formatNumber(queueDepth)} / ${formatNumber(payload.queue_capacity ?? 0)}`;
  $("#metric-lane").textContent = laneStatus;
  $("#metric-coverage").textContent = formatPercent(physicalCoverage);
  $("#metric-loss").textContent = formatNumber(ledgerLoss);
  const routeLabel = fullGpu ? "Full GPU" : payload.full_gpu_fallback ? "Mixed fallback" :
    mixedRoute || `${payload.compiled_stage_a_mode ?? state.settings.stageAMode} / ${payload.gpu_pipeline ?? state.settings.gpuPipeline} / ${payload.scan_mode ?? state.settings.scanMode}`;
  $("#metric-route").textContent = routeLabel;
  const strictSec = Number(payload.strict_sec ?? 0);
  const javaSec = Number(payload.java_worldgen_sec ?? 0);
  setText("#metric-time-label", fullGpu ? "GPU time" : "strict/java");
  $("#metric-time").textContent = fullGpu ? `${Number(payload.gpu_sec ?? 0).toFixed(3)}s` : `${strictSec.toFixed(3)}s / ${javaSec.toFixed(3)}s`;
  $("#metric-gpu-fill").textContent = fullGpu ? "—" : `${gpuFill.toFixed(1)}%`;
  $("#metric-gpu-slots").textContent = fullGpu ? "—" : `${formatNumber(gpuInflight)} / ${formatNumber(gpuSlots)}`;
  setText("#telemetry-output-cap-drops", formatNumber(outputCapDrops));
  setText("#telemetry-survivor-cap-drops", formatNumber(survivorCapDrops));
  setText("#telemetry-queue-drops", formatNumber(queueDrops));
  setText("#telemetry-adaptive-drops", formatNumber(adaptiveDrops));
  setText("#telemetry-physical-coverage", formatPercent(physicalCoverage));
  setText("#telemetry-validation-authority", String(payload.validation_authority ?? "native/cubiomes"));
  setText("#telemetry-cpu-candidates", formatNumber(cpuCandidates));
  const rejects = deriveRejectRates(payload);
  telemetryStore.ingest(
    {
      rate: nonNegativeNumber(payload.rate_sps),
      rawPlacementRate,
      placementSurvivorRate,
      strictConsumedRate,
      verifiedRate,
      queueSaturation: nonNegativeNumber(payload.queue_saturation_percent ?? payload.queue_saturation_pct),
      queueSize: queueDepth,
      queueCapacity: nonNegativeNumber(payload.queue_capacity),
      strictWorkers: nonNegativeNumber(payload.strict_worker_count),
      droppedSurvivors: nonNegativeNumber(payload.dropped_survivors),
      outputCapDrops,
      survivorCapDrops,
      queueDrops,
      adaptiveDrops,
      physicalCoverage,
      queueFullEvents: nonNegativeNumber(payload.queue_full_events),
      queuePushWaitMs: nonNegativeNumber(payload.queue_push_wait_time_ms),
      gpuUtil: nonNegativeNumber(payload.gpu_busy_percent ?? payload.placement_gpu_busy_percent ?? payload.gpu_utilization_estimate),
      gpuInflight,
      gpuSlots,
      placementBatchSize: nonNegativeNumber(payload.placement_batch_size),
      gpuBatchKernelMs: nonNegativeNumber(payload.gpu_batch_kernel_ms),
      gpuHostGapMs: nonNegativeNumber(payload.gpu_host_gap_ms),
      gpuPipelineFill: gpuFill,
      stageA: rejects.stageARate,
      stageB: rejects.stageBRate,
      biome: rejects.biomeRate,
      java: rejects.javaRate
    },
    {
      route: routeLabel,
      processed,
      valid: nonNegativeNumber(payload.cpu_hits),
      cpuCandidates,
      fullGpu,
      gpuSec: nonNegativeNumber(payload.gpu_sec),
      strictSec,
      javaSec
    }
  );
}

function setRunning(running: boolean): void {
  state.running = running;
  telemetryStore.setRunning(running);
  if (!running) {
    state.paused = false;
  }
  document.querySelector<HTMLButtonElement>('[data-action="run"]')!.disabled = running;
  document.querySelector<HTMLButtonElement>('[data-action="loot-preview"]')!.disabled = running;
  document.querySelector<HTMLButtonElement>('[data-action="pause"]')!.disabled = !running;
  document.querySelector<HTMLButtonElement>('[data-action="stop"]')!.disabled = !running;
  const snapshot = document.querySelector<HTMLButtonElement>('[data-action="snapshot"]')!;
  snapshot.disabled = !running || !state.settings.terminalMode;
  snapshot.title = state.settings.terminalMode ? "Print current matches" : "Enable Terminal mode before running a scan";
  document.querySelector<HTMLButtonElement>('[data-action="pause"] span')!.textContent = state.paused ? "Resume" : "Pause";
  $("#run-status").textContent = running ? "Running" : "Idle";
}

function updateCollection(target: HTMLInputElement): void {
  const collection = target.dataset.collection;
  const index = Number(target.dataset.index ?? -1);
  const field = target.dataset.field;
  if (!collection || !field || !Number.isInteger(index) || index < 0) {
    return;
  }
  const value = target.value;
  if (collection === "constraints" && state.constraints[index]) {
    const beforeFamily = structureSettingsFamily(state.constraints[index].structure);
    (state.constraints[index] as unknown as Record<string, string>)[field] = value;
    if (supportsModernPlacement(state.settings.mcVersion.trim()) &&
        ((field === "structure" && modernStructureNeedsMixed(value)) || field === "mode" || field === "anchor")) {
      if (ringModesAvailable() && field === "mode") state.settings.scanMode = state.constraints[index].mode;
      else state.settings.scanMode = modernQueryNeedsMixed() ? "mixed" : field === "mode" && value === "placement" ? "placement" : field === "anchor" ? state.settings.scanMode : "mixed";
      for (const row of state.constraints) row.mode = defaultConstraintMode();
      syncControlsFromState();
    }
    if (field === "structure") {
      if (!ringModesAvailable() && state.settings.scanMode === "strict" && supportsModernPlacement(state.settings.mcVersion.trim())) {
        state.settings.scanMode = "mixed";
        for (const row of state.constraints) row.mode = "mixed";
        syncControlsFromState();
      }
      state.constraints[index].dimension = defaultDimensionForStructure(value);
      if (structureSettingsFamily(value) !== beforeFamily) {
        state.constraints[index].structureSettings = undefined;
      } else {
        pruneConstraintStructureSettings(state.constraints[index]);
      }
      if (structureRequiresStrict(effectiveStructureForConstraint(state.constraints[index]))) {
        state.constraints[index].mode = "strict";
      }
      renderConstraints();
      renderLoot();
      refreshIcons();
      syncDropdowns();
    }
    if (field === "dimension") {
      const dimension = normalizeDimensionName(value);
      state.constraints[index].dimension = dimension;
      const allowed = structuresForDimension(dimension);
      if (!allowed.includes(state.constraints[index].structure)) {
        state.constraints[index].structure = allowed[0] ?? state.constraints[index].structure;
        state.constraints[index].structureSettings = undefined;
      }
      renderConstraints();
      renderLoot();
      refreshIcons();
      syncDropdowns();
    }
    if (field === "id" || field === "mode" || field === "anchor") {
      if (field === "mode" && structureRequiresStrict(effectiveStructureForConstraint(state.constraints[index]))) {
        state.constraints[index].mode = "strict";
      }
      renderConstraints();
      renderLoot();
      refreshIcons();
      syncDropdowns();
    }
  } else if (collection === "biomes" && state.biomes[index]) {
    (state.biomes[index] as unknown as Record<string, string>)[field] = value;
    if (field === "point") syncScanControls();
  } else if (collection === "loot" && state.loot[index]) {
    (state.loot[index] as unknown as Record<string, string>)[field] = value;
    if (advanced && field === "required") {
      const host=document.querySelector<HTMLElement>('[data-loot-counts="'+index+'"]');
      if (host) host.innerHTML=lootCounts(state.loot[index]);
    }
    if (field === "constraint" || field === "source") {
      if (field === "constraint") state.loot[index].source = "auto";
      renderLoot();
      refreshIcons();
      syncDropdowns();
    }
  }
}

function performanceSettings(version: string, mode: Settings["scanMode"]) {
  const mixed263 = supportsModernPlacement(version.trim()) && mode === "mixed";
  return {
    batchSize: "max",
    executionMode: "max-throughput",
    stageAMode: "multi",
    gpuPipeline: "async",
    gpuInflightBatches: "auto",
    safetyCompleteness: mixed263 ? "exact" : "approximate",
    strictSurrogate: mixed263 ? "off" : "lightspeed",
    candidateCapMode: "none",
    mixedSurvivorCap: "0",
    mixedAdaptiveThrottling: false,
    strictWorkers: "0",
  } satisfies Partial<Settings>;
}

function smartSettings(version: string) {
  return { scanMode: "mixed", ...performanceSettings(version, "mixed") } satisfies Partial<Settings>;
}

function defaultConstraintMode(): ConstraintRow["mode"] {
  if (!supportsModernPlacement(state.settings.mcVersion.trim())) return "strict";
  if (ringModesAvailable()) return state.settings.scanMode;
  return state.settings.scanMode === "mixed" ? "mixed" : "placement";
}

function applyPreset(name: "starter" | "trial" | "ancient" | "portal-loot" | "max-performance" | "smart-mode"): void {
  if (name === "starter") {
    const version263 = supportsModernPlacement(state.settings.mcVersion.trim());
    if (version263) state.settings.scanMode = "mixed";
    const mode = defaultConstraintMode();
    state.constraints = [
      { id: "v1", structure: "village", dimension: "overworld", anchor: "origin", radius: "96", mode },
      { id: "rp1", structure: "ruined_portal", dimension: "overworld", anchor: version263 ? "origin" : "constraint:v1", radius: "80", mode }
    ];
  } else if (name === "trial" || name === "ancient") {
    const modern = supportsModernPlacement(state.settings.mcVersion.trim());
    if (modern) state.settings.scanMode = "mixed";
    const trial = name === "trial";
    state.constraints = [{
      id: trial ? "tc1" : "ac1", structure: trial ? "trial_chambers" : "ancient_city",
      dimension: "overworld", anchor: "origin", radius: trial ? "256" : "512",
      mode: modern ? "mixed" : trial ? "placement" : "strict"
    }];
    state.biomes = modern || trial ? [] : [{ point: "origin", dimension: "overworld", y: "80", radius: "128", allowed: "cherry_grove,meadow" }];
    state.loot = [];
  } else if (name === "portal-loot") {
    Object.assign(state.settings, {
      mcVersion: supportsModernPlacement(state.settings.mcVersion.trim()) ? state.settings.mcVersion.trim() : "26.4",
      scanMode: state.settings.scanMode === "mixed" ? "mixed" : "placement",
      start: "0",
      count: "1018",
      maxPrint: "20",
      outputMode: "lift64",
      upper16: "0",
      defaultAnchor: "origin",
      safetyCompleteness: "exact",
      stageAMode: "auto",
      gpuBackend: "cuda",
      candidateCapMode: "none",
      strictSurrogate: "off"
    } satisfies Partial<Settings>);
    state.constraints = [{ id: "rp1", structure: "ruined_portal", dimension: "overworld", anchor: "fixed:320,144", radius: "1", mode: "placement" }];
    state.biomes = [];
    state.loot = [{ constraint: "rp1", source: "auto", required: "lodestone:1" }];
  } else if (name === "max-performance") {
    Object.assign(state.settings, performanceSettings(state.settings.mcVersion, state.settings.scanMode));
  } else if (name === "smart-mode") {
    Object.assign(state.settings, smartSettings(state.settings.mcVersion));
  }
  renderAll();
}

document.addEventListener("input", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLInputElement) && !(target instanceof HTMLTextAreaElement)) {
    return;
  }
  if (target.dataset.setting) {
    const key = target.dataset.setting as keyof Settings;
    (state.settings as unknown as Record<string, string | boolean>)[key] =
      target instanceof HTMLInputElement && target.type === "checkbox" ? target.checked : target.value;
    if (key === "mcVersion" || key === "scanMode") {
      if (supportsModernPlacement(state.settings.mcVersion.trim())) {
        if (!ringModesAvailable() && (state.settings.scanMode === "strict" || modernQueryNeedsMixed())) {
          state.settings.scanMode = "mixed";
          syncControlsFromState();
        }
        for (const row of state.constraints) row.mode = defaultConstraintMode();
      }
      renderConstraints();
      renderLoot();
      refreshIcons();
      syncDropdowns();
      syncScanControls();
    }
    updateCommandPreview();
    return;
  }
  if (target.dataset.collection && target instanceof HTMLInputElement) {
    const editingId = target.dataset.field === "id" && document.activeElement === target;
    updateCollection(target);
    if (editingId && !target.isConnected) {
      const replacement = document.querySelector<HTMLInputElement>(
        '[data-field="id"][data-index="' + target.dataset.index + '"]'
      );
      replacement?.focus({ preventScroll: true });
      replacement?.setSelectionRange(target.selectionStart, target.selectionEnd);
    }
    updateCommandPreview();
    if (target.dataset.lootAutocomplete === "true") {
      validateLootInput(target);
      showLootAutocomplete(target);
    }
  }
});

document.addEventListener("focusin", (event) => {
  const target = event.target;
  if (target instanceof HTMLInputElement && target.dataset.lootAutocomplete === "true") {
    showLootAutocomplete(target);
  }
});

document.addEventListener("keydown", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLInputElement) || target.dataset.lootAutocomplete !== "true") {
    return;
  }
  if (event.key === "Escape") {
    hideLootAutocomplete();
    return;
  }
  if ((event.key === "Enter" || event.key === "Tab") && activeLootAutocompleteInput === target && activeLootAutocompleteItems.length > 0) {
    event.preventDefault();
    applyLootAutocompleteSuggestion(target, activeLootAutocompleteItems[0]);
  }
});

document.addEventListener("change", (event) => {
  const target = event.target;
  if (target instanceof HTMLInputElement && target.dataset.structureSetting === "true") {
    const index = Number(target.dataset.index);
    const group = target.dataset.group ?? "";
    const value = target.dataset.value ?? "";
    const row = state.constraints[index];
    if (row && group && value) {
      const def = structureSettingsDefinitionFor(row.structure);
      const option = def?.groups.find((entry) => entry.id === group)?.options.find((entry) => entry.id === value);
      if (option?.disabled) {
        target.checked = false;
        return;
      }
      const next = settingsForConstraint(row);
      const values = new Set(next[group] ?? []);
      if (target.checked) {
        values.add(value);
      } else {
        values.delete(value);
      }
      if (values.size > 0) {
        next[group] = [...values];
      } else {
        delete next[group];
      }
      row.structureSettings = Object.keys(next).length > 0 ? next : undefined;
      if (ringModesAvailable()) {
        row.mode = state.settings.scanMode;
      } else if (structureSettingsNeedStrictStage(row) && supportsModernPlacement(state.settings.mcVersion.trim())) {
        state.settings.scanMode = "mixed";
        for (const constraint of state.constraints) constraint.mode = "mixed";
        syncControlsFromState();
      } else if (structureRequiresStrict(effectiveStructureForConstraint(row))) {
        row.mode = "strict";
      } else if (structureSettingsNeedStrictStage(row) && row.mode === "placement") {
        row.mode = state.settings.scanMode === "mixed" ? "mixed" : "strict";
      }
      renderConstraints();
      updateCommandPreview();
      refreshIcons();
      syncDropdowns();
    }
    return;
  }
  if (
    target instanceof HTMLInputElement &&
    target.id === "telemetry-history"
  ) {
    const ms = Number.parseInt(target.value, 10);
    if (Number.isFinite(ms) && ms > 0) {
      telemetryStore.setHistoryMs(ms);
    }
  }
});

document.addEventListener("input", (event) => {
  const target = event.target;
  if (
    target instanceof HTMLInputElement &&
    target.id === "telemetry-history" &&
    target.type === "range"
  ) {
    const ms = Number.parseInt(target.value, 10);
    if (Number.isFinite(ms) && ms > 0) {
      telemetryStore.setHistoryMs(ms);
    }
  }
});

let kofiArmed = false;
let kofiTimer = 0;
const KOFI_LABEL = "Ko-fi";
const KOFI_PROMPT = "Click again to tip";

function setKofiLabel(text: string): void {
  const span = document.querySelector<HTMLSpanElement>('[data-action="open-kofi"] span');
  if (span) span.textContent = text;
}

function disarmKofi(): void {
  kofiArmed = false;
  if (kofiTimer) {
    window.clearTimeout(kofiTimer);
    kofiTimer = 0;
  }
  setKofiLabel(KOFI_LABEL);
}

document.addEventListener("click", async (event) => {
  const backdrop = (event.target as HTMLElement).closest<HTMLElement>("[data-constraint-settings-backdrop]");
  if (backdrop && event.target === backdrop) {
    closeConstraintSettingsDialog();
    return;
  }

  const tabButton = (event.target as HTMLElement).closest<HTMLElement>("[data-tab-target]");
  if (tabButton) {
    const targetTab = tabButton.dataset.tabTarget ?? "builder";
    if (targetTab === "docs") {
      await window.helixSeed.openDocs();
      return;
    }
    setActiveTab(targetTab);
    return;
  }

  const seriesToggle = (event.target as HTMLElement).closest<HTMLElement>("[data-series]");
  if (seriesToggle) {
    const key = seriesToggle.dataset.series ?? "";
    const series = telemetryStore.getSeries().find((entry) => entry.key === key);
    if (series) {
      telemetryStore.setSeriesVisible(key, !series.visible);
    }
    return;
  }

  const resultFilterButton = (event.target as HTMLElement).closest<HTMLButtonElement>("[data-result-filter]");
  if (resultFilterButton) {
    const filter = resultFilterButton.dataset.resultFilter;
    if (filter === "all" || filter === "placement" || filter === "strict") {
      state.resultStageFilter = filter;
      renderSeeds();
    }
    return;
  }


  const lootSuggestion = (event.target as HTMLElement).closest<HTMLElement>("[data-loot-suggestion]");
  if (lootSuggestion && activeLootAutocompleteInput) {
    applyLootAutocompleteSuggestion(activeLootAutocompleteInput, lootSuggestion.dataset.lootSuggestion ?? "");
    return;
  }

  if (
    activeLootAutocompleteInput &&
    event.target !== activeLootAutocompleteInput &&
    !(event.target as HTMLElement).closest(".loot-autocomplete-menu")
  ) {
    hideLootAutocomplete();
  }

  const button = (event.target as HTMLElement).closest<HTMLElement>("[data-action]");
  if (!button) {
    const seed = (event.target as HTMLElement).closest<HTMLElement>("[data-seed]");
    if (seed) {
      const value = seed.dataset.seed ?? "";
      const copied = await copyText(value);
      seed.classList.add("copied");
      $("#run-status").textContent = copied ? `Copied ${value}` : `Copy failed: ${value}`;
      window.setTimeout(() => seed.classList.remove("copied"), 900);
    }
    return;
  }
  const action = button.dataset.action;
  try {
    if (action === "drop-rule") {
      const row=state.constraints[Number(button.closest<HTMLElement>("[data-owner]")!.dataset.owner)];
      row.rules?.splice(Number(button.closest<HTMLElement>("[data-rule]")!.dataset.rule),1);
      syncAdvanced();
    } else if (action === "distinct") {
      const source=state.constraints[Number(button.dataset.index)];
      let next=state.constraints.length+1;
      while (state.constraints.some(row=>row.id.trim()==="c"+next)) next++;
      const rules:RuleDraft[]=[];
      state.constraints.forEach((row,ref)=>{
        if (row.dimension===source.dimension && row.structure===source.structure)
          rules.push({metric:"start_chunks",ref,min:"1",max:""});
      });
      state.constraints.push({id:"c"+next,dimension:source.dimension,structure:source.structure,
        anchor:source.anchor,radius:source.radius,mode:"mixed",structureSettings:structuredClone(source.structureSettings),rules});
      syncAdvanced();
      document.querySelector<HTMLElement>(".constraint-row:last-child [data-field=id]")?.focus();
    } else if (action === "heights") {
      openHeights();
    } else if (action === "add-constraint") {
      let nextId = state.constraints.length + 1;
      while (state.constraints.some((row) => row.id.trim() === "c" + nextId)) nextId++;
      state.constraints.push({ id: "c" + nextId, structure: "village", dimension: "overworld", anchor: "origin", radius: "64", mode: defaultConstraintMode() });
      renderAll();
      document.querySelector<HTMLElement>('.constraint-row:last-child [data-field="id"]')?.focus();
    } else if (action === "remove-constraint") {
      const removed = Number(button.dataset.index);
      state.constraints.splice(removed, 1);
      for (const row of state.constraints) {
        row.rules=row.rules?.filter(r=>r.ref!==removed);
        for (const r of row.rules??[]) if (r.ref>removed) r.ref--;
        if (row.levelIndex === removed) {
          row.levelIndex = undefined;
          row.levelTolerance = undefined;
        } else if (row.levelIndex !== undefined && row.levelIndex > removed) row.levelIndex--;
      }
      closeConstraintSettingsDialog();
      renderAll();
    } else if (action === "open-constraint-settings") {
      renderConstraintSettingsDialog(Number(button.dataset.index));
    } else if (action === "close-constraint-settings") {
      closeConstraintSettingsDialog();
    } else if (action === "clear-constraint-settings") {
      const index = Number(button.dataset.index);
      if (state.constraints[index]) {
        state.constraints[index].structureSettings = undefined;
        renderConstraints();
        document.querySelectorAll<HTMLInputElement>("[data-structure-setting]").forEach((input) => {
          input.checked = false;
        });
        updateCommandPreview();
        refreshIcons();
        syncDropdowns();
      }
    } else if (action === "add-biome") {
      state.biomes.push({ point: "origin", dimension: "overworld", y: "64", radius: "0", allowed: "plains" });
      if (modernQueryNeedsMixed()) {
        state.settings.scanMode = "mixed";
        syncControlsFromState();
      }
      renderAll();
      document.querySelector<HTMLElement>('.biome-row:last-child [data-field="point"]')?.focus();
    } else if (action === "remove-biome") {
      state.biomes.splice(Number(button.dataset.index), 1);
      renderAll();
    } else if (action === "add-loot") {
      const target = lootTargets()[0];
      if (!target) return;
      state.loot.push({constraint: target.id.trim(), source: "auto", required: ""});
      renderAll();
      document.querySelector<HTMLElement>('.loot-row:last-child [data-loot-autocomplete]')?.focus();
    } else if (action === "remove-loot") {
      state.loot.splice(Number(button.dataset.index), 1);
      renderAll();
    } else if (action === "preset-starter") {
      applyPreset("starter");
    } else if (action === "preset-trial") {
      applyPreset("trial");
    } else if (action === "preset-ancient") {
      applyPreset("ancient");
    } else if (action === "preset-portal-loot") {
      applyPreset("portal-loot");
    } else if (action === "preset-max-performance") {
      applyPreset("max-performance");
    } else if (action === "preset-smart-mode") {
      applyPreset("smart-mode");
    } else if (action === "open-kofi") {
      if (kofiArmed) {
        disarmKofi();
        await window.helixSeed.openExternal("https://ko-fi.com/E1E41ZL4SR");
      } else {
        kofiArmed = true;
        setKofiLabel(KOFI_PROMPT);
        if (kofiTimer) window.clearTimeout(kofiTimer);
        kofiTimer = window.setTimeout(() => disarmKofi(), 2500);
      }
    } else if (action === "copy-command") {
      await copyText($("#command-preview").textContent ?? "");
    } else if (action === "clear-output") {
      clearOutput();
    } else if (action === "toggle-telemetry") {
      telemetryStore.setPaused(!telemetryStore.isPaused());
    } else if (action === "export-telemetry") {
      exportTelemetrySnapshot();
    } else if (action === "toggle-fps") {
      telemetryFpsVisible = !telemetryFpsVisible;
      telemetryChart?.setFpsVisible(telemetryFpsVisible);
      button.classList.toggle("active", telemetryFpsVisible);
      button.setAttribute("title", telemetryFpsVisible ? "Hide FPS overlay" : "Show FPS overlay");
    } else if (action === "open-repo" && state.context) {
      await window.helixSeed.openPath();
    } else if (action === "run" || action === "loot-preview") {
      $("#action-error").hidden = true;
      const compiled = buildCompiled(action === "loot-preview");
      const query = compiled.query;
      const args = buildArgs(compiled.scan, query);
      const settings = { ...state.settings, ...compiled.scan };
      if (action === "loot-preview") {
        if (settings.scanMode !== "mixed") throw new Error("Select Mixed for GPU loot preview.");
        if (args.includes("--save-txt") || args.includes("--print-closest"))
          throw new Error("Clear Verified TXT and turn off Print Closest for a preview.");
        args.push("--gpu-loot-preview");
      }
      previewResults = action === "loot-preview";
      $("#results-heading").textContent = previewResults ? "GPU predictions · Unverified" : "Found seeds";
      $('[data-result-filter="strict"]').textContent = previewResults ? "Predictions" : "Verified";
      $("#metric-valid + small").textContent = previewResults ? "Predicted" : "Valid";
      $("#metric-verified-rate + small").textContent = previewResults ? "Predicted/s" : "Verified/s";
      if (supportsModernPlacement(settings.mcVersion.trim()) && settings.scanMode === "mixed") {
        state.resultStageFilter = "strict";
      } else if (supportsModernPlacement(state.settings.mcVersion.trim()) && state.activeScanMode === "mixed") {
        state.resultStageFilter = "all";
      }
      displayLimit = Number(args[args.indexOf("--max-print") + 1]);
      savingMatches = args.includes("--save-txt");
      state.activeScanMode = settings.scanMode;
      clearOutput();
      scanOutput = settings.outputMode;
      scanVersion = settings.mcVersion;
      scanUpper = args.includes("--upper16") ? BigInt(args[args.indexOf("--upper16") + 1])
        : BigInt.asUintN(64, BigInt(settings.start.trim() || "0")) >> 48n;
      setActiveTab("results");
      setRunning(true);
      const result = await window.helixSeed.startScan({ query, args });
      if (!result.ok) {
        showError(result.error ?? "Failed to start scanner.");
        setRunning(false);
      }
    } else if (action === "pause") {
      if (!state.running) {
        return;
      }
      const next = state.paused ? "resume" : "pause";
      await window.helixSeed.sendControl(next);
      state.paused = !state.paused;
      document.querySelector<HTMLButtonElement>('[data-action="pause"] span')!.textContent = state.paused ? "Resume" : "Pause";
      $("#run-status").textContent = state.paused ? "Paused" : "Running";
    } else if (action === "snapshot") {
      if (state.running) await window.helixSeed.sendControl("snapshot");
    } else if (action === "stop") {
      appendOutput("[ui] Stopping scanner...");
      $("#run-status").textContent = "Stopping…";
      await window.helixSeed.stopScan();
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    updateCommandPreview();
    showError(message);
  }
});

enableUpdates();
window.helixSeed.onLine(appendOutput);
window.helixSeed.onProgress((payload) => applyProgress(payload));
window.helixSeed.onSeed((seed) => {
  const parsed = parseSeedPayload(seed);
  if (streamedSeedIds.has(parsed.id)) return;
  streamedSeedIds.add(parsed.id);
  state.foundSeeds.push(parsed);
  if (!seedRenderFrame) seedRenderFrame = requestAnimationFrame(flushSeedRows);
});
window.helixSeed.onExit((payload) => {
  flushSeedRows();
  setRunning(false);
  if (payload.error) showError(payload.error);
  appendOutput(`[ui] Scanner exited with code ${payload.code ?? "null"}${payload.signal ? ` (${payload.signal})` : ""}.`);
  flushTerminal();
  $("#run-status").textContent = payload.error ? "Failed" : payload.stopped ? "Stopped" : "Complete";
});

function finishLoadingScreen(): void {
  const screen = document.querySelector<HTMLElement>("#loading-screen");
  $("#app").inert = false;
  document.body.classList.add("loading-ready");
  screen?.classList.add("fade-out");
  window.setTimeout(() => {
    screen?.remove();
    document.body.classList.remove("loading", "loading-ready");
  }, 350);
}

async function boot(): Promise<void> {
  state.context = await window.helixSeed.getContext();
  initializeTelemetry();
  renderAll();
}

void boot().catch((error) => {
  showError(`Failed to initialize: ${error instanceof Error ? error.message : String(error)}`);
}).finally(finishLoadingScreen);


function supportsModernPlacement(version?: string): boolean {
  return ["26.1","26.1.1","26.1.2","26.2","26.3","26.4","26.4.1"].includes(version ?? "");
}
