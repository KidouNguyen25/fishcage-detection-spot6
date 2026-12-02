# SPOT6 Parallel Installers Design

**Date:** 2026-09-03

**Goal:** Deliver new AI and Traditional Setup.exe files that can be installed and enabled together in the same QGIS 3/4 profiles, while leaving the existing 0.6.0 installers unchanged.

## Identity map

| Variant | Plugin folder/ID | Processing provider ID | Local app data | Registry key |
|---|---|---|---|---|
| AI Parallel | `spot6_cage_detection_ai` | `spot6cage_ai` | `%LOCALAPPDATA%\SPOT6CageDetection-AI` | `HKCU\Software\SPOT6CageDetectionAI` |
| Traditional Parallel | `spot6_cage_detection_traditional` | `spot6cage_traditional` | `%LOCALAPPDATA%\SPOT6CageDetection-Traditional` | `HKCU\Software\SPOT6CageDetectionTraditional` |

Each parallel variant also gets its own Inno Setup `AppId` and output filename. The existing `spot6_cage_detection`, `spot6cage`, `SPOT6CageDetection`, and legacy AppId remain the compatibility path for the current 0.6.0 installers.

## Runtime and installer behavior

- The builder writes a small install-identity module into each parallel plugin and records the same identity in `release_manifest.json`.
- The QGIS front end derives its data root, menu label, provider ID, and Quick Run dispatch ID from that identity; no process-global environment variable is used, so both variants can run in one QGIS process.
- Profile install/verify/uninstall scripts read the manifest/plugin identity and enable or remove only their own plugin key and folder.
- The parallel installer uses a distinct app root and registry key, so AI and Traditional have independent runtime/model/recovery state and uninstall transactions.
- Existing non-parallel builds keep legacy defaults and behavior.

## Build outputs

The new files will be named:

- `SPOT6CageDetectionSetup-0.6.0-AI-Parallel-x64.exe`
- `SPOT6CageDetectionSetup-0.6.0-Traditional-Parallel-x64.exe`

## Verification

- Unit/static tests assert both identity maps and edition-specific provider IDs.
- Transaction tests install both stages into one temporary QGIS root and assert both plugin directories and INI enablement survive.
- The builder tests assert parallel manifest identity and distinct payload data roots.
- Inno compile, SHA-256 generation, and a clean-room install/verify check are run for both new Setup.exe files.

## Compatibility note

Processing model/script references to the legacy `spot6cage:...` IDs continue to target the old installers. Parallel installations intentionally expose `spot6cage_ai:...` and `spot6cage_traditional:...` to avoid provider collisions.
