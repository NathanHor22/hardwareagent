# Third-party notices

Sunday's own code and data are under the MIT licence in [LICENSE](LICENSE). The files below come from other people and keep their own licences.

## three.js

`scripts/three-r160.min.js` bundles three.js 0.160.0 and some of its add-ons. Its MIT licence and copyright notice are in [scripts/three.LICENSE](scripts/three.LICENSE).

## CERN KiCad Libraries

The pin contracts in `data/pin-contracts/*.json` are derived from the CERN KiCad Libraries:

- Source: https://gitlab.com/ohwr/cern-kicad-libs at commit `586ee4280b33f1a7e98dfdae74f74d691005b3cf`
- Copyright 2024-2025 CERN (from the library's `.reuse/dep5`)
- Licence: CERN Open Hardware Licence Version 2 - Permissive (SPDX `CERN-OHL-P-2.0`). The full text is in [data/pin-contracts/CERN-OHL-P-2.0.txt](data/pin-contracts/CERN-OHL-P-2.0.txt), copied from the library's `LICENSES/CERN-OHL-P-2.0.txt`.
- Modified on 2026-12-17 by `scripts/import_pin_contracts.py`. It read each part's row in `CERN.sqlite`, its symbol in `SchLib` and its footprint in `PcbLib`, kept the pin numbers, names and electrical types and the pad numbers, types, shapes, positions and sizes, and wrote them as JSON. Each contract names its files, their git blob ids and this notice in `source`.
- The library is provided "as is" with no express or implied warranties of any kind. See section 5 of the licence. CERN does not endorse Sunday.

## build123d (downloaded, not shipped)

Sunday's optional CAD runtime downloads build123d 0.14.0 (https://github.com/gumyr/build123d, Apache License 2.0) and its dependencies, pinned in `requirements-cad.txt`, among them cadquery-ocp-novtk 8.0.1.1.0 (OCP, Python bindings for OpenCascade; Apache License 2.0 for the bindings, LGPL-2.1 with the OpenCascade exception for OpenCascade itself). They are installed from PyPI into a separate environment outside the plugin folder, only at the casing stage and only after the user agrees. None of their files are in this repository. Each package keeps its own licence in its installed metadata.

## OpenAI physical-engineering plugin (approach adapted)

Parts of `scripts/pcb_checks.py` (`run_kicad_checks`, `_findings` and `fab_files`) follow the approach of `plugins/physical-engineering/scripts/board.py` and `circuit.py` in OpenAI's community plugins (https://github.com/openai/community-plugins, read at commit `7df7a417be7200bd0e25f66e8d8860f020835c3b`): the kicad-cli ERC, DRC, Gerber and drill commands and their options, requiring each report's own sections even when KiCad exits 0, refusing a project that ignores an essential rule, and checking the Gerber job and Excellon files before zipping them. The code was rewritten for Sunday on 2026-12-18; no file was copied. That repository is under the Apache License 2.0; its text is in [scripts/openai-physical-engineering.LICENSE](scripts/openai-physical-engineering.LICENSE). Its licence file names no copyright holder. Nothing was taken from the plugin's GPL firmware example. Sunday's board router (`scripts/pcb_route.py`) is its own: OpenAI's scripts apply routes a person or model planned and do not route.

## Board data from makers' and fabs' documents

`data/pcb/land-patterns.json` gives the 0805 pads as read from page 1 of Würth Elektronik's WCAP-CSGP 885012207098 data sheet (the recommended reflow land pattern), with the PDF's SHA-256. `data/pcb/jlcpcb-2layer.json` quotes JLCPCB's published PCB capabilities page (https://jlcpcb.com/capabilities/pcb-capabilities, read 2026-12-18). Both are short factual readings with their sources, not copies of the documents. Sunday draws its own symbols and footprints from these readings and the pin contracts; nothing comes from the KiCad, Espressif or Seeed libraries.

## Not shipped

The official KiCad libraries (https://gitlab.com/kicad/libraries) and Espressif's KiCad library (https://github.com/espressif/kicad-libraries) are under CC-BY-SA 4.0, by their `LICENSE.md` files. GitHub lists Seeed's OPL KiCad library as CC-BY-SA 4.0 too. The KiCad and Espressif exception covers designs made with the libraries, not passing on the library data itself, which must stay CC-BY-SA. Sunday ships no pin contract made from them. A user may import one for their own use with `add_part` / `pin_contract`. It stays in their private state.
