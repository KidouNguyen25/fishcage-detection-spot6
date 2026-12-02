# SPOT6 Parallel Installers Implementation Plan

> **For agentic workers:** Execute this plan inline in the current task, one checkbox group at a time. Keep the existing 0.6.0 installers unchanged.

**Goal:** Build two new SPOT6 0.6.0 Setup.exe files with independent plugin, provider, app-data, registry, and QGIS profile identities so AI and Traditional can run side by side.

**Architecture:** Add one generated install-identity contract shared by the plugin, manifest, and PowerShell scripts. The parallel build mode changes only the identity values and installer destinations; legacy mode preserves the existing IDs and paths. Both parallel providers remain in the same QGIS process without environment-variable switching.

**Tech Stack:** Python standard library, PyQGIS plugin code, PowerShell 5.1, Inno Setup 6.7.3, pytest.

**Spec:** `docs/superpowers/specs/2026-09-03-spot6-parallel-installers-design.md`

## Global Constraints

- Preserve the existing legacy plugin ID `spot6_cage_detection` and provider ID `spot6cage`.
- Parallel IDs are `spot6_cage_detection_ai`/`spot6cage_ai` and `spot6_cage_detection_traditional`/`spot6cage_traditional`.
- Parallel AI and Traditional use separate `%LOCALAPPDATA%` roots and HKCU registry keys.
- Do not add runtime dependencies or change detection/model behavior.
- Do not delete or overwrite the existing 0.6.0 release artifacts.

### Task 1: Add failing identity and provider tests

**Files:**
- Modify: `tests/test_release_contract.py`
- Modify: `tests/test_install_release_transaction.py`
- Modify: `tests/test_offline_release_builder.py`
- Create: `tests/test_parallel_identity.py`

- [ ] Add tests that require an explicit parallel identity map, manifest fields, dynamic provider IDs, dynamic Quick Run dispatch, and both plugin IDs enabled in one temporary QGIS profile.
- [ ] Run the new tests and confirm they fail because the identity contract and parallel installer mode do not exist yet.

### Task 2: Implement the shared identity contract and plugin runtime wiring

**Files:**
- Create: `plugin/spot6_cage_detection/core/install_identity.py`
- Modify: `plugin/spot6_cage_detection/core/release_contract.py`
- Modify: `plugin/spot6_cage_detection/core/env.py`
- Modify: `plugin/spot6_cage_detection/plugin.py`
- Modify: `plugin/spot6_cage_detection/provider.py`
- Modify: `plugin/spot6_cage_detection/algorithms/alg00_quick_run.py`
- Modify: `installer/build_offline_release.py`

- [ ] Define legacy defaults and the two parallel identity records in dependency-free Python.
- [ ] Make `env.tool_data_dir()` select the identity-specific app-data root and make the builder stamp identity fields into the manifest.
- [ ] Make the provider/menu/Quick Run use the identity-specific provider and user-facing names.
- [ ] Make the builder generate each variant's identity module and metadata while preserving legacy output when parallel mode is off.
- [ ] Run the identity tests and confirm they pass.

### Task 3: Make profile install, verify, uninstall, and Inno setup variant-aware

**Files:**
- Modify: `installer/install_profiles.ps1`
- Modify: `installer/uninstall_profiles.ps1`
- Modify: `installer/install_release.ps1`
- Modify: `installer/verify_install.py`
- Modify: `installer/verify_install.ps1`
- Modify: `installer/SPOT6CageDetection.iss`
- Modify: `installer/make_setup.ps1`

- [ ] Resolve the plugin ID from the staged/installed manifest, with legacy fallback for old tests and releases.
- [ ] Enable, replace, rollback, verify, and uninstall only the resolved plugin folder and INI key.
- [ ] Add a parallel build switch that selects distinct AppId, app root, registry key, and output suffix for AI and Traditional.
- [ ] Run transaction tests that install both variants into the same QGIS root and confirm both remain enabled.

### Task 4: Update release tests and user instructions

**Files:**
- Modify: `tests/test_installer_editions.py`
- Modify: `tests/test_release_contract.py`
- Modify: `docs/user/HUONG_DAN_CAI_DAT.md`
- Modify: `docs/END_USER_RELEASE.md`

- [ ] Document the two new `-Parallel` Setup filenames and the new Processing provider IDs.
- [ ] Add static checks for distinct AppIds, destinations, and output names.
- [ ] Run the focused installer/contract test set.

### Task 5: Build and verify the two new Setup.exe files

**Files:**
- Create: `installer/build-0.6.0-Parallel-AI/`
- Create: `installer/build-0.6.0-Parallel-Traditional/`
- Create: `dist/SPOT6_Cage_Detection_PARALLEL_0.6.0/SPOT6CageDetectionSetup-0.6.0-AI-Parallel-x64.exe`
- Create: `dist/SPOT6_Cage_Detection_PARALLEL_0.6.0/SPOT6CageDetectionSetup-0.6.0-Traditional-Parallel-x64.exe`

- [ ] Build the Traditional parallel payload and compile its Setup.exe.
- [ ] Build the AI parallel payload and compile its Setup.exe.
- [ ] Verify both files' hashes, embedded names, and payload manifests.
- [ ] Run the clean-room installer/profile verifier for both variants and report any environment-gated checks honestly.
