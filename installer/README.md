# HelixSeed Setup

The native Windows x64 setup in Setup.cpp installs the packaged beta into a new or empty folder. It offers desktop and Start menu shortcuts and an optional source ZIP. Choose a GPU backend inside HelixSeed.

## Automatic prerequisites

The only download users need to start is the Windows x64 Setup EXE. Setup checks the Visual C++ x64 runtime, Java 25 JDK and Prism Launcher. Selecting Install starts missing components through WinGet, using the official winget source and accepting its package agreements. Windows may ask for administrator approval. If WinGet is unavailable, Setup downloads versioned installers directly and checks their SHA-256 hashes against installer/Prerequisites.h. These pins come from the corresponding WinGet manifests. Review package URLs, architectures, hashes and silent options when updating pins.

The CUDA driver indicator checks for nvcuda.dll. Install a compatible NVIDIA driver to use CUDA features. Windows tar.exe is required for extraction. Users sign in to Prism and launch their chosen Minecraft version for checks that use game files.

Setup verifies local files against the hashes embedded in the EXE. An unreadable or mismatched ZIP beside Setup is left untouched. For the app, Setup next checks the saved ZIP under `%LOCALAPPDATA%\Programs\HelixSeed\Packages`. If no matching copy is available, Setup downloads and verifies a fresh package. After installation, Setup saves the verified Windows ZIP in that folder for offline reuse.

For offline installation, put missing component packages beside the installer using the exact filenames and checksums from Prerequisites.h. The app package is always required. The source package is needed only if selected.

## Build and test

After changing the logo, run `./installer/build-icon.ps1` before packaging the desktop app. Prepare the versioned Windows package and source archives with `release/archive.py` and `release/archive-source.py`. Run `./installer/build-setup.ps1` with PowerShell 7 and Zig. The build pins both SHA-256 hashes in Setup. Rebuild Setup whenever either archive changes.

For offline testing keep the Windows package beside Setup. Include the source archive there to test the optional source copy. Setup uses Windows tar.exe to extract the app. It verifies each selected archive before extraction.

For online installation Setup fetches missing files from the HelixSeed-MC/HelixSeed GitHub release tagged v followed by the UI version. The release assets must use the exact filenames and bytes used to build Setup. For this beta the files are HelixSeed-0.9.0-beta.3-win-x64.zip and HelixSeed-0.9.0-beta.3-source.zip. The build does not publish them.

## Legacy source installer
A small, single-file Win32 installer that clones HelixSeed and builds it from
source.

## What it does

1. Detects the toolchain it needs (`git`, `npm`, `cl`, `nvcc`, `javac`, optionally `mvn`).
2. Asks where to install (defaults to `%LOCALAPPDATA%\HelixSeed`).
3. Installs missing required tools with winget: Git, Node.js/npm, Visual Studio
   Build Tools, CUDA Toolkit, and Microsoft OpenJDK.
4. `git clone --depth=1 https://github.com/HelixSeed-MC/HelixSeed`.
5. Runs the build pipeline in order:
   - `cuda\build_cuda.bat` - CUDA prefilter (`gpu_filter.dll`)
   - `native\build_scanner_core.bat` - native scanner (`scanner_native.exe`)
   - `cubiomes_26.1.2_fork\build_windows.bat` - native cubiomes library (`lib.dll`)
   - `GPULootSeedFinder` via system Maven, bundled Maven, or the Maven wrapper
   - `npm install` and `npm run dist:win` in `ui-ts`
6. Reports the path of the packaged `HelixSeed.exe` and offers to launch it.

The installer never silently installs toolchains for you. If a prerequisite is
missing, its button opens a winget install command in a console so the user can
see what is happening. Maven is the exception: `installer.zip` includes
`tools\apache-maven-*-bin.zip`, and the installer extracts that copy locally
when system Maven is absent.

## Building the installer

You need the MSVC toolchain. From a Developer Command Prompt, or any shell where
`cl.exe` is available:

```bat
cd installer
build.bat
```

That produces `HelixSeedInstaller.exe` in this directory.

### Optional Code Signing

Unsigned installers have poor Windows SmartScreen and antivirus reputation,
especially when they clone source code and launch build tools. To sign the
installer during the build, set one of these before running `build.bat`:

```bat
set HELIXSEED_SIGN_PFX=C:\path\to\certificate.pfx
set HELIXSEED_SIGN_PASSWORD=your-pfx-password
build.bat
```

or, for a certificate already in the Windows certificate store:

```bat
set HELIXSEED_SIGN_SHA1=YOUR_CERT_THUMBPRINT
build.bat
```

An EV code-signing certificate gives the best SmartScreen result. A standard
OV certificate is still useful, but reputation usually builds gradually.

## Running

```bat
HelixSeedInstaller.exe
```

It installs to `%LOCALAPPDATA%\HelixSeed` by default and launches the app at the
end.

## Required Tools

| Tool | Purpose | Where to get it |
| --- | --- | --- |
| git | Clone source | https://git-scm.com/download/win |
| Node.js | Build the Electron UI | https://nodejs.org/ |
| MSVC | Compile native code | Visual Studio Build Tools |
| CUDA | Compile the GPU prefilter | https://developer.nvidia.com/cuda-toolkit |
| JDK 16+ | Build/run loot and Java validation | https://learn.microsoft.com/java/openjdk/download |
| Maven | Bundled in `installer.zip`; system Maven can also be used | https://maven.apache.org/ |

The installer can discover Visual Studio Build Tools through `vswhere`, so it
does not need to be launched from a Developer Command Prompt. If Build Tools
were installed in a custom location, set `HELIXSEED_VSROOT` to that installation
root before building the installer.

## Release Zip Layout

`installer.zip` should contain:

```text
HelixSeedInstaller.exe
tools/
  apache-maven-<version>-bin.zip
```

All other missing required build tools are installed through winget from the
installer UI.

## Why a custom installer?

The HelixSeed build has several discrete phases: CUDA, native C++, cubiomes,
Java, and Node/Electron. The installer is intentionally a thin wrapper around the
existing build scripts rather than duplicating their logic.
