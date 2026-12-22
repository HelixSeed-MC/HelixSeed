import { createHash } from "node:crypto";
import { execFile, spawn } from "node:child_process";
import { createWriteStream, promises as fs } from "node:fs";
import path from "node:path";
import { pipeline } from "node:stream/promises";
import { promisify } from "node:util";

const repo = "HelixSeed-MC/HelixSeed";
const system = path.join(process.env.SystemRoot || "C:\\Windows", "System32");
const versionPattern = /^(\d+)\.(\d+)\.(\d+)(?:-beta\.(\d+))?$/;

export function newer(candidate: string, current: string): boolean {
  const a = versionPattern.exec(candidate);
  const b = versionPattern.exec(current);
  if (!a || !b) return false;
  for (let i = 1; i <= 4; i++) {
    const x = Number(a[i] ?? Infinity), y = Number(b[i] ?? Infinity);
    if (x !== y) return x > y;
  }
  return false;
}

type Release = {
  tag_name: string;
  draft: boolean;
  prerelease: boolean;
  body?: string;
  assets: { name: string; digest: string; size: number }[];
};

export function selectRelease(release: Release, current: string) {
  const version = release.tag_name.replace(/^v/, "");
  if (release.draft || release.prerelease || !newer(version, current)) return;
  const root = `HelixSeed-${version}-win-x64`;
  const asset = release.assets.find(a => a.name === root + ".zip");
  if (!asset || !/^sha256:[a-f0-9]{64}$/.test(asset.digest) ||
      !Number.isSafeInteger(asset.size) || asset.size <= 0) return;
  return {
    version, root, size: asset.size, digest: asset.digest,
    notes: (release.body || "").trim().slice(0, 16000),
    url: `https://github.com/${repo}/releases/download/${release.tag_name}/${asset.name}`
  };
}

export type Update = NonNullable<ReturnType<typeof selectRelease>>;

export async function latest(current: string) {
  const response = await fetch(`https://api.github.com/repos/${repo}/releases/latest`, {
    headers: { "User-Agent": "HelixSeed/" + current },
    signal: AbortSignal.timeout(12000)
  });
  if (!response.ok) throw new Error("Release check failed " + response.status);
  return selectRelease(await response.json() as Release, current);
}

export async function stageUpdate(update: Update, install: string, progress: (percent: number) => void) {
  const work = await fs.mkdtemp(path.join(path.dirname(install), ".helix-update-"));
  const zip = path.join(work, "release.zip");
  try {
    const response = await fetch(update.url, { signal: AbortSignal.timeout(1800000) });
    if (!response.ok || !response.body || !response.url.startsWith("https://")) throw new Error("Download failed");
    let bytes = 0, last = -1;
    const hash = createHash("sha256");
    await pipeline(response.body, async function* (source) {
      for await (const chunk of source) {
        bytes += chunk.length;
        if (bytes > update.size) throw new Error("Unexpected file size");
        hash.update(chunk);
        const percent = Math.floor(bytes / update.size * 100);
        if (percent !== last) progress(last = percent);
        yield chunk;
      }
    }, createWriteStream(zip, { flags: "wx" }));
    if (bytes !== update.size || "sha256:" + hash.digest("hex") !== update.digest)
      throw new Error("Checksum mismatch");
    await promisify(execFile)(path.join(system, "tar.exe"), ["-xf", zip], { cwd: work, windowsHide: true });
    await fs.unlink(zip);
    const staged = path.join(work, update.root);
    const pkg = JSON.parse(await fs.readFile(path.join(staged, "resources/app/package.json"), "utf8"));
    if (pkg.version !== update.version) throw new Error("Wrong package version");
    for (const file of ["HelixSeed.exe", "resources/native/scanner_native.exe", "resources/app/dist/main/main.js", "resources/app/dist/renderer/index.html"]) {
      if (!(await fs.stat(path.join(staged, file))).isFile()) throw new Error("Incomplete package");
    }
    return { work, staged, install };
  } catch (error) {
    await fs.rm(work, { recursive: true, force: true });
    throw error;
  }
}

export type Staged = Awaited<ReturnType<typeof stageUpdate>>;

// Wait for the helper to open a handle to this process before allowing Electron to exit.
export async function launchHelper(files: Staged) {
  const helper = path.join(files.work, "update.exe");
  await fs.copyFile(path.join(process.resourcesPath, "update.exe"), helper);
  const child = spawn(helper, [String(process.pid), files.install, files.staged], {
    detached: true, windowsHide: true, cwd: files.work, stdio: ["ignore", "pipe", "ignore"]
  });
  await new Promise<void>((resolve, reject) => {
    const timer = setTimeout(() => {
      child.kill();
      reject(new Error("Updater timed out"));
    }, 15000);
    function failed() {
      clearTimeout(timer);
      reject(new Error("Updater unavailable"));
    }
    child.once("error", failed);
    child.once("exit", failed);
    child.stdout.once("data", data => {
      if (String(data) !== "READY") {
        child.kill();
        failed();
        return;
      }
      clearTimeout(timer);
      child.stdout.destroy();
      child.unref();
      resolve();
    });
  });
}
