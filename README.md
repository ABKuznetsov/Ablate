# Ablate — LA-ICP-MS Data Analysis

![Python](https://img.shields.io/badge/Python-3.11–3.15-blue.svg)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)
![License](https://img.shields.io/badge/License-MPL%202.0-green.svg)
![Release](https://img.shields.io/github/v/release/ABKuznetsov/Ablate)

**Ablate** is an open-source application for processing and quantifying laser ablation inductively coupled plasma mass spectrometry (LA-ICP-MS) data. It supports interactive data review, reproducible batch workflows, and scientific plugins.

## Download

**[Download Ablate 0.8.6 Full for Windows x64](https://github.com/ABKuznetsov/Ablate/releases/download/v0.8.6/Ablate_Setup_x64_Full.exe)**. Includes Python, Tk, Qt, PDF support and Scientific Core for offline setup.

**[Download Ablate 0.8.6 Light for Windows x64](https://github.com/ABKuznetsov/Ablate/releases/download/v0.8.6/Ablate_Setup_x64.exe)** · [Installer in this branch](installer/windows/Ablate_Setup_x64.exe). Tk works offline. Qt may need a download if it is missing from Sci.

**[Download Ablate 0.8.11 for macOS 14+ · Apple Silicon (.pkg)](https://github.com/ABKuznetsov/Ablate/releases/download/v0.8.11/Ablate-0.8.11-macOS-arm64.pkg)** · [SHA-256](https://github.com/ABKuznetsov/Ablate/releases/download/v0.8.11/Ablate-0.8.11-macOS-arm64.pkg.sha256) · [Release notes](https://github.com/ABKuznetsov/Ablate/releases/tag/v0.8.11)

In Qt and Tk on macOS, pinch to zoom along the X axis around the pointer. Scroll vertically with two fingers to zoom or horizontally to pan a zoomed plot.

To upgrade on macOS or from Windows version 0.8.5 or earlier, save your project, quit Ablate and run the installer over the existing copy. Ablate reuses a compatible Sci environment. Both Windows builds include Scientific Core 0.2.1b8 and the Ablate Qt desktop plugin 1.2.26.

Qt offers the full analysis workspace. If Qt is unavailable or the download fails, you can work offline with the bundled Tk desktop.

The macOS installer is unsigned and has not been notarized by Apple.

## Key features

- Import of experimental data, including iolite projects.
- Interactive signal visualization, interval selection, and batch processing.
- Background correction, despiking, and sensitivity drift correction.
- Quantitative analysis using external reference materials and internal standards.
- Measurement uncertainty estimation and quality assurance and control (QA/QC).
- Spot analysis and quantitative line profiling.
- Reusable analytical methods, guided workflows, and processing history.
- Publication-quality figures and export to Excel, CSV, OriginPro, and PlotBook.
- Support for open-source and proprietary scientific plugins.
- SDK for developing, testing, and integrating custom analytical algorithms.

Ablate is built on the modular **Scientific Core** architecture, providing a flexible and reproducible environment for scientific data analysis while allowing researchers to develop and integrate independent computational methods.

## Running from source

Use a 64-bit CPython 3.11–3.15. The built-in desktop needs Tk. Batch processing works without a GUI toolkit. Run these commands in the checkout. Replace `python` with the path to a compatible interpreter if needed.

```sh
python -IBS prepare.py
python -IB launcher/sci.py --probe
python -IB launcher/sci.py
```

The launcher searches Sci for an existing compatible Python and, for the Qt desktop, PySide6 6.5–6.x. Tk works offline. QtPdf is only needed to read PDF certificates. The exact versions in `app.json` and `requirements.txt` describe the recovery downloads. Selecting Qt reuses a working installation first. If a download is needed, Ablate installs the pinned Qt packages into its own environment.

## PlotBook reports in Ablate 0.8.11

Review signals, set intervals and export raw data in Ablate. In Qt or Tk, choose **Export → PlotBook report (.pbf)** to prepare an editable report on the processed series. Choose a brief summary, a detailed report, a report with calibrated distance profiles, or **Geochemistry · REE / CI** for chondrite-normalised patterns. The detailed report includes sample concentrations, uncertainty estimates, calibration pairs, limits and quality control when available.

The report links plots to native worksheets and includes notebooks for sample and profile observations. Shaded bands show median absolute deviation, observed ranges or within-profile standard deviation as indicated on each plot.

All templates flag estimates below configured detection, quantification and reporting limits. The brief report includes the affected measurements and thresholds. Choosing a subset of channels also limits the coverage table to those analytes. Desktop and CLI exports stage the database on the destination drive and keep earlier editions intact.

Choose **Modern · Carlito** (default) or **Academic · Liberation Serif** in the report dialog. Ablate includes [Carlito](laicp/fonts/OFL-Carlito.txt) and [Liberation Serif](laicp/fonts/OFL-LiberationSerif.txt) under SIL OFL 1.1. PlotBook needs its own access to the fonts to render the selected style. See the [PlotBook integration notes](docs/plotbook-fonts.md).

You can generate reports without installing PlotBook. Each export keeps existing files intact. The workbook records its edition, the ACF and processing revisions, and independent schema and template versions. See the [report and versioning guide](docs/plotbook.md).

## Batch processing

Inspect the [application contract](docs/application.md) and run a [sample workflow](docs/workflow.json) locally. The batch launcher uses the invoking Python without setting up Tk or Qt.

```sh
python -IB launcher/sci.py --cli --describe
python -IB launcher/sci.py --cli --demo --group-by sample
python -IB launcher/sci.py --cli --demo --plotbook demo-v001.pbf
python -IB launcher/sci.py --cli --demo --plotbook profiles-v001.pbf --plotbook-template profiles
python -IB launcher/sci.py --cli --demo --workflow docs/workflow.json
```

Use `--group-by kind`, `sample` or `time` to include groups in the JSON summary. Each group's indices refer to the original measurement order, starting at 1.

Replace `--demo` with a project or measurement files. Add `--save-project processed.acf` to save a new project. A workflow can call registered actions and permitted scientific methods. Input paths, output paths and permission grants stay outside the workflow.

## Component updates on Windows

**Help → Check for updates** offers compatible Shell and Scientific Core packages separately. They reuse the installed Sci environment and the selected desktop. The Windows installers remain available for the base launcher.

On Ablate 0.8.6 with Qt, update **Ablate · Qt** to **1.2.28** in Plugin Center and restart. Then use **Help → Check for updates** to install **Shell 0.8.8**. The [Windows update bundle](https://github.com/ABKuznetsov/Ablate/releases/download/components-v0.8.8/Ablate_Shell_Update_0.8.8.zip) contains both components for offline installation. To install the [Shell wheel](https://github.com/ABKuznetsov/Ablate/releases/download/components-v0.8.8/ablate_shell-0.8.8-py3-none-any.whl) directly, choose **Help → Check for updates → Manage versions → Shell → From file…**.

## Plugins

In **Plugin Center → Repositories**, add up to eight public GitHub repositories. The [Ablate catalog](desktop_plugins/catalog.json) is always available as a source. Open **Check for updates** to review versions, publishers and checksums. Daily checks only announce updates to installed plugins. Downloads and permission changes require your action.

Choose **Plugins → Create your own plugin** to save an SDK or instructions for selected features. The SDK includes a snapshot of the active interface, plugin permissions and runtime versions. See the [authoring guide](docs/plugins.md).

The [Qt desktop](desktop_plugins/qt) ships as the `shell-qt` plugin. Plugin Center can update its windows, plots and tools independently of Ablate and PySide6. Restart Ablate after an update. To recover using the built-in Tk interface, run `python -IB launcher/sci.py --safe-tk`.

Use the package menu to remove a plugin, including an optional included package. **Restore from included packages** in Plugin Center brings back packages removed from your profile. **Help → What’s new** shows the changes in the installed application version.

Tk and Qt read the same [workbench description](laicp/composition.py). Open **View → Series summary** or use its toolbar button to check integration windows and review status for the current series. Run `python -B -m laicp.jsonui --layout` for the base tree or `--active-layout` for the tree with permitted plugins. An independently installed Python renderer can register an `ablate.desktop.v1` entry point and use the [desktop API](laicp/desktop_api.py).

See the [plugin publishing guide](docs/plugins.md) for an example repository, the offline catalog builder and storage locations.

## Repository guide

| Directory | Contents |
| --- | --- |
| [laicp](laicp) | Processing, project formats, CLI and built-in Tk desktop |
| [laicp/plugin_host](laicp/plugin_host) | Plugin inventory and permissions |
| [laicp/display](laicp/display) | Shared display models and SVG output |
| [desktop_plugins](desktop_plugins) | Plugin sources, scientific packages and release catalog |
| [desktop_plugins/qt](desktop_plugins/qt) | Qt entry point, windows, rendering and the distributable `plugin.zip` |
| [launcher](launcher) | Sci discovery, Windows launcher sources and update manifests |
| [installer/windows](installer/windows) | Windows x64 installer |
| [scripts](scripts) | Plugin publication and maintenance tools |
| [vendor](vendor) | Core version pin and local, untracked SDK wheels |

After editing the Qt plugin, build its next release and verify the catalog. Use the next plugin version in the first command.

```sh
python -IBS scripts/build_plugin_catalog.py --qt-version 1.2.12
python -IBS scripts/build_plugin_catalog.py --check
```

## License

Ablate is distributed under the **Mozilla Public License 2.0 (MPL-2.0)**.
