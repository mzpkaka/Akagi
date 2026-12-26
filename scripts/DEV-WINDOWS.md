# Windows development setup

These scripts set up a source checkout; they do not build the standalone NSIS installer.

## One-time setup

Open PowerShell in the repository root and run:

    Set-ExecutionPolicy -Scope Process Bypass
    .scriptssetup-dev-windows.ps1

The script installs/checks Visual Studio 2022 Build Tools with the C++ workload
(may request UAC), Git, Rust stable, Node.js LTS, Python 3.12 and Java 21.
It downloads protoc into .devtools, installs frontend npm dependencies, and
fetches Akagi's pinned Python 3.12 + uv runtime under runtime/.

A network connection and several GB of free disk space are recommended.
Model weights are downloaded separately.

## Install the three models

    .scriptsinstall-models-windows.ps1

This downloads Mortal, Mikiri and Epsilon runtimes/weights. Epsilon also uses
the Java 21 JDK installed during setup.

## Launch the development build

    .scriptsun-dev-windows.ps1

This runs cargo run against the local Vite frontend. Keep the terminal open
to see build output and logs. Vite handles frontend hot reload while running.

## Notes

- Run from the repository root on Windows x64.
- The Visual Studio C++ workload is required for Tauri/Rust native compilation.
- If PATH was updated by an installer, close and reopen PowerShell before retrying.
- Rerun the setup script to repair dependencies.
- This workflow does not create the standalone Windows installer.
