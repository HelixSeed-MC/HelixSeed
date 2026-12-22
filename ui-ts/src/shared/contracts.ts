export type ScannerProgress = {
  processed?: number;
  completed_seeds?: number;
  average_rate_sps?: number;
  total?: number;
  pct?: number;
  rate_sps?: number;
  stage_a_survivors?: number;
  stage_a5_survivors?: number;
  cpu_candidate_inputs?: number;
  stage_b_structure_survivors?: number;
  stage_c_biome_survivors?: number;
  stage_a_rejects?: number;
  stage_a5_rejects?: number;
  stage_b_exact_rejects?: number;
  stage_c_biome_rejects?: number;
  gpu_hits?: number;
  cpu_hits?: number;
  mismatches?: number;
  biome_rejected?: number;
  sculpt_rejected?: number;
  java_worldgen_rejected?: number;
  loot_rejected?: number;
  cap_pruned?: number;
  gpu_sec?: number;
  gpu_pipeline?: string;
  route_reason?: string;
  full_gpu_seeds?: number;
  full_gpu_fallback?: boolean;
  scan_mode?: string;
  raw_placement_seeds_per_sec?: number;
  placement_rate_sps?: number;
  strict_rate_sps?: number;
  strict_consumed_per_sec?: number;
  queue_depth?: number;
  queue_size?: number;
  queue_capacity?: number;
  queue_saturation_percent?: number;
  queue_saturation_pct?: number;
  strict_worker_count?: number;
  placement_survivors_per_sec?: number;
  strict_verified_per_sec?: number;
  dropped_survivors?: number;
  lossless_required?: boolean;
  lossless_ok?: boolean;
  scan_lane?: string;
  range_start?: string;
  placement_output_omitted?: number;
  logical_seeds_requested?: number;
  physical_seeds_checked?: number;
  placement_physical_seeds?: number;
  sampled_skipped_seeds?: number;
  gpu_total_hits?: number;
  gpu_emitted_survivors?: number;
  output_cap_drops?: number;
  survivor_cap_drops?: number;
  queue_drops?: number;
  adaptive_drops?: number;
  candidate_cap_prunes?: number;
  java_vanilla_validation?: boolean;
  validation_authority?: string;
  mc_version_token?: string;
  data_authority?: string;
  queue_full_events?: number;
  queue_push_wait_time_ms?: number;
  placement_gpu_busy_percent?: number;
  gpu_busy_percent?: number;
  gpu_utilization_estimate?: number;
  gpu_inflight_batches?: number;
  placement_batch_size?: number;
  gpu_async_slots_available?: number;
  gpu_batch_kernel_ms?: number;
  gpu_host_gap_ms?: number;
  gpu_pipeline_fill_percent?: number;
  strict_sec?: number;
  sculpt_sec?: number;
  java_worldgen_sec?: number;
  loot_sec?: number;
  compiled_stage_a_mode?: string;
  terminal_mode?: boolean;
  done?: boolean;
};

export type ScanStartRequest = {
  query: unknown;
  args: string[];
};

export type ScanStartResult = {
  ok: boolean;
  error?: string;
  command?: string;
  scannerPath?: string;
  repoRoot?: string;
};

export type AppContext = {
  repoRoot: string;
  scannerPath: string;
  scannerExists: boolean;
  packaged: boolean;
};

export type ScanExit = {
  error?: string;
  stopped?: boolean;
  code: number | null;
  signal: NodeJS.Signals | null;
};

export type SeedTarget = {
  id: string;
  structure: string;
  dimension: string;
  variant: string;
  point?: { x: number; y: number; z: number; kind: "town_center" | "portal_chest" | "treasure_chest" | "first_piece" };
  x: number;
  z: number;
};

export type AreaMap = {
  gpu: boolean;
  labels: string[];
  biomes: Record<number,string>;
  // Row-major groups of base surface Y, biome ID, packed material and piece ID.
  cells: number[];
};

export type UpdateStatus = {
  version: string;
  current: string;
  notes: string;
  size: number;
  phase: "available" | "downloading" | "preparing" | "waiting" | "restarting" | "error";
  percent?: number;
  error?: string;
};
