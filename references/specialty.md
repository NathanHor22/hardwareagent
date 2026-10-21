# Specialty components: memory, FPGA, vision and voice
Reviewed 21 October 2026. This addition contains 13 non-duplicate records and three partial logical connection patterns. It is a bounded seed, with no current stock, price or EasyEDA library mapping.

## Choosing the right class
Serial NOR Flash is useful for firmware and larger assets. EEPROM is useful for settings and small data that must survive power removal. Their drivers and erase/write behavior differ. GD25Q64E and the exact XTX XT25F64FSSIGT are NOR options; Fudan FM24C02B/FM24C256A are I2C EEPROM and FM25640 uses SPI. [GD25Q64E datasheet](https://download.gigadevice.com/Datasheet/DS-00484-GD25Q64E-Rev1.6.pdf), [XTX product record](https://www.xtxtech.com/Products/info.aspx?productModel=XT25F64FSSIGT), [Fudan selector](https://eng.fmsh.com/ea78de2e-2f5a-e700-2221-7101cff37d8d/).

Tang Nano boards provide an accessible Gowin FPGA route for custom digital interfaces and HDL work. They need a constraints file, correct bank voltages, clocks and timing analysis alongside wiring. Nano 9K and Nano 20K are board records; their FPGA chips are not counted as extra components here. [Nano 9K datasheet](https://dl.sipeed.com/fileList/TANG/Nano%209K/1_Specification/Sipeed_Tang_nano_9K_Datasheet_ENV1.0.pdf), [Nano 20K datasheet](https://dl.sipeed.com/fileList/TANG/Nano_20K/1_Datasheet/Sipeed%20Tang%20nano%2020K%20Datasheet%20V1.3-en_US.pdf).

MaixCAM2 is a camera-focused Linux/AI platform rather than a small peripheral MCU. It is a candidate for later local perception work; actual parts recognition will still need labeled imagery, OCR, uncertain-candidate handling and evaluation on the user's bench. Select the actual RAM/camera/accessory configuration. [Official MaixCAM2 overview](https://wiki.sipeed.com/hardware/en/maixcam/maixcam2.html).

VC-02 and HLK-V20 offer offline voice commands. CI1302 is a chip-level route within a specialist speech ecosystem. Offline command recognition does not establish open-ended conversational capability. Confirm the supported language, custom-command workflow, firmware protocol, microphone acoustics and speaker path. [VC-02 current specification](https://aithinker-static.oss-cn-shenzhen.aliyuncs.com/docs/Public%20Document%20Center/VoiceModule/vc/Specification/VC-02_V1.0.2%20Specification-20260421.pdf), [HLK-V20](https://www.hlktech.com/cn/Goods-98.html), [Chipintelli selector](https://crm.chipintelli.com/en/chip/index.html?category_id=189).

WinnerMicro W800 and W806 extend the MCU search beyond Arm and Espressif. W800 has wireless functionality; W806 has no RF. Choose the right SDK target and exact pin multiplexing. [W800 specification](https://doc.winnermicro.net/download/soc_pdf/w800/chip_specification.pdf), [W806 product page](https://www.winnermicro.com/html/1/156/248/571.html), [official comparison](https://doc.winnermicro.net/w800/en/2.3-beta.2/soc_guides/index.html).

## Evidence and revision notes
- Every source retained in the JSON was opened and its relevant page or document excerpt read. Optional source retrieval_status distinguishes page_read from document_excerpt_read. No search-only technical source is retained.
- XTX's product page was readable; its linked full PDF was not retrieved. Fudan's selector was readable, but linked datasheets timed out. Those records require exact datasheets before wiring.
- Older Sipeed comparison material lists 32 Mbit Flash for Tang Nano 20K; board datasheet v1.3 lists 64 Mbit. The latter is retained with a revision warning. Confirm the physical board revision.
- VC-02's 2026 document separates 3.6–5 V supply from 3.3 V UART levels and marks DAC outputs reserved. This illustrates why chip headline features cannot automatically become module connections.
- Chipintelli's selector repeats newer-family text near older CI13XX entries. CI1302 records only its specific row facts. An older indexed CI1302 PDF link returned 404.
- W800/W806 documents and overview pages do not always use identical GPIO/resource counting. The catalogue omits disputed counts.
- No device has been purchased, measured, brought up or tested. Supply-chain and electrical validation remain separate steps.

## Chinese discovery terms
| Goal | Search phrases |
|---|---|
| Nonvolatile memory | 串行 NOR Flash, SPI 闪存, EEPROM, 电可擦除, 页写入, 写保护 |
| Find exact memory variant | 完整型号, 封装, 电压版本, JEDEC ID, SFDP, 替代料 |
| FPGA development | 高云 FPGA, 唐 FPGA, 开发板, 约束文件, 引脚约束, 时序约束, 下载器 |
| AI camera | AI 视觉开发板, 视觉模组, 边缘 AI, 相机传感器, 镜头接口 |
| Offline speech | 离线语音模块, 命令词, 唤醒词, 自定义词条, 麦克风, 串口协议 |
| Supplier documents | 原理图, 规格书, 硬件版本, 固件版本, 参考设计 |

Prefer manufacturer-linked stores for board configuration, and traceable distributors for exact memory chips. Marketplace titles and identical module shapes are discovery evidence. Verify the full code, rail voltage, board revision and supplied firmware before generating connections.

## Partial patterns
The Flash and UART templates are device-specific partial signal topologies. The EEPROM bus template additionally uses [NXP's I2C specification](https://www.nxp.com/docs/en/user-guide/UM10204.pdf) for common bus behavior. None specifies a physical pin number or constitutes a complete schematic.
