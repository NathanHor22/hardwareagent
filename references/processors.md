# Processor and wireless component research
Reviewed 21 October 2026. This is a sourced seed catalogue, not a census of all available components. It contains 38 records and five partial connection patterns. Stock, price, seller provenance and EasyEDA library IDs have not been checked.

## How to use this catalogue
Search families first, then resolve the complete ordering code, package, silicon revision, source document revision and firmware toolchain. A module, a bare chip and a USB development board are separate objects even when sellers use one headline for all three. Family-level entries are discovery leads; resource maxima are not interchangeable with an exact variant's specifications.

## Useful ecosystem choices
- WCH CH32V003 is a compact RISC-V control option; CH32V203 adds USB and a CAN controller, while CH32X035 adds a Type-C PD PHY. Their programming interfaces and power networks need device-specific documents. [WCH CH32V003](https://github.com/openwch/ch32v003), [CH32V203](https://github.com/openwch/ch32v20x), [CH32X035](https://github.com/openwch/ch32x035).
- Puya, GigaDevice, Artery, MindMotion, Nations and Xiaohua provide several routes to Arm-based control designs. Treat their SDKs, debug support and pin functions independently; a familiar-looking part number does not establish STM32 compatibility. [Puya catalogue](https://www.puyasemi.com/py32_xilie.html), [GigaDevice exact selector example](https://www.gigadevice.com/product/mcu/entry-level-mcus/gd32e23x-series/gd32e230), [Artery](https://arterychip.com/en/product/AT32F403A.jsp), [Nations](https://www.nationstech.com/product/general/n32g/n32g03x/n32g031), [Xiaohua](https://www.xhsc.com.cn/product/1244.html).
- ESP32 variants solve different jobs: C3 is a compact Wi-Fi/BLE option; S3 has richer application resources; C6 adds IEEE 802.15.4 alongside Wi-Fi 6; H2 is for BLE/802.15.4 endpoints; P4 needs separate wireless connectivity. [Espressif product selection](https://www.espressif.com/en/products/socs/).
- Bouffalo chips and Ai-Thinker modules extend the Chinese wireless ecosystem beyond ESP32. Ai-WB2 uses BL602; Ai-M61 uses BL618; Ai-M62 uses BL616. Choose the matching SDK and module-specific pad definitions. [Ai-WB2](https://docs.ai-thinker.com/en/wb2/), [Ai-M61](https://docs.ai-thinker.com/en/ai_m61/index.html), [Ai-M62](https://docs.ai-thinker.com/en/ai_m62/index.html), [BouffaloSDK](https://github.com/bouffalolab/bouffalo_sdk).
- PADAUK OTP devices suit fixed tiny logic when the programming workflow is acceptable; STC retains a 1T 8051 ecosystem. [PADAUK datasheet](https://www.padauk.com.tw/upload/doc/PMS15A,PMS150C%20datasheet_CN_V110_20230216.pdf), [STC8H8K64U](https://stcmicro.com/stc/stc8h8k64u.html).
- Nordic nRF52840, RP2040 and STM32G031K8 are useful reference choices for radio, flexible digital I/O and small general control respectively. [Nordic brief](https://www.nordicsemi.com/-/media/Software-and-other-downloads/Product-Briefs/nRF52840-SoC-product-brief.pdf), [RP2040](https://www.raspberrypi.com/products/rp2040/specifications/), [ST](https://www.st.com/en/microcontrollers-microprocessors/stm32g031k8.html).

## Chinese sourcing vocabulary
These are search phrases, not endorsements or assertions of current availability.

| English intent | Chinese query terms |
|---|---|
| MCU / selection | 单片机, 微控制器, 选型, 国产 MCU |
| Datasheet / reference | 数据手册, 产品手册, 参考手册, 勘误表 |
| Minimum working system | 最小系统, 硬件设计指南, 参考原理图 |
| Board / module | 开发板, 核心板, 模组, 模块, 评估板 |
| Programming tools | 下载器, 烧录器, 仿真器, 调试器, 量产烧录 |
| Packaging / order code | 封装, 完整型号, 订货型号, 丝印 |
| Supply chain | 原装, 正品, 授权代理, 现货, 交期, 样片 |
| Assembly | 贴片, SMT, BOM, 替代料, 引脚兼容 |

Start with manufacturer direct/authorized channels or a traceable distributor such as LCSC/立创商城 for exact-code checking. Taobao, 1688 and AliExpress are useful discovery channels for unusual modules and development boards; require photos, complete codes, module documents, schematic and revision rather than treating a seller title as a datasheet.

## Data conflicts and confidence gaps
1. WCH's current indexed Chinese CH32V003 page says 17 KB Flash; its official GitHub says 16 KB. The JSON leaves Flash unset and records the conflict. Resolve against the exact current device datasheet.
2. The official CH58x repository groups CH582M/CH583M resources. This catalogue deliberately avoids assigning every grouped maximum, supply mode or memory allocation to each chip.
3. Beken's BK7231N English heading and body disagree about Bluetooth generation. The JSON does not assert a Bluetooth version. Obtain current device/revision documentation before relying on Bluetooth features.
4. MindMotion's product text was readable through the search index, but direct page/PDF fetches failed. Those two records are manufacturer-derived discovery data; manual datasheet retrieval remains required.
5. Puya's dynamic family selector did not expose all rows in text. PY32F003 and PY32F030 are conservative discovery entries; PY32F002BW15U7 is an exact record from a readable manufacturer product page.
6. No chip-to-pad map, power-sequencing compliance, RF layout, regulator sizing, approved vendor stock, pricing or firmware build has been validated. Five connection patterns use logical signals and are partial design aids.
7. Future work should add verified exact variants, manufacturer CAD resources, LCSC IDs, authoritative top-mark tables, reference schematics, errata ingestion, programmer support, RF certifications and measured board bring-up results.

## Webcam identification implications
For each sighting, retain overview and close-up photos, OCR text, dimensions, board revision, connector labels and candidate matches. A recognisable development-board outline is only candidate evidence. RF shields can hide the chip; a module marking may identify a family without its flash/antenna suffix. Mark electrical ratings, passive values, authenticity and working condition as unresolved until labels, documents or measurements establish them. The agent should request a close-up or a measurement when candidates differ electrically.

## Connection-pattern evidence
The partial ESP32-C3 patterns are grounded in [Espressif's schematic checklist](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32c3/schematic-checklist.html) and [boot-mode instructions](https://docs.espressif.com/projects/esptool/en/latest/esp32c3/advanced-topics/boot-mode-selection.html). The RP2040 patterns follow [Hardware design with RP2040](https://datasheets.raspberrypi.com/rp2040/hardware-design-with-rp2040.pdf). They deliberately omit physical pin numbers and cannot be used as complete schematics.

The independent audit clarified MM32F3270: its official datasheet distinguishes standard operation up to 96 MHz from maximum operation up to 120 MHz. The component record preserves this qualification and the indexed-only retrieval status; exact operating conditions still require the full datasheet.
