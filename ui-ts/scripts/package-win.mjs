import fs from "node:fs";
import path from "node:path";
import { packageFor, uiRoot, repoRoot } from "./package-shared.mjs";
import "./stage-resources.mjs";

await packageFor({
  platform: "win32",
  arch: "x64",
  icon: fs.existsSync(path.join(uiRoot, "build", "icon.ico")) ? path.join(uiRoot, "build", "icon.ico") : undefined,
  outDir: path.join(repoRoot, process.env.HELIXSEED_BETA === "1" ? "dist-beta" : "dist-ts"),
  gpuFilterName: "gpu_filter.dll",
  gpuFilterOpenclName: "gpu_filter_opencl.dll",
});
