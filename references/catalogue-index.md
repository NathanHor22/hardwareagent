# Component catalogue index

Reviewed seed: 149 component/family/module/board entries; 61 canonical manufacturer names; 10 finished-device guides; 24 conditional connection patterns; 12 build architectures.

This is a human index of the local library. Orderable suffixes, component package-pad mapping, market stock and complete circuits require further verification. Use the tools to read full records and sources.

The engineering layer adds 14 circuit blocks, 3 specific board/header profiles and 12 evidence checklists. See [project engineering](project-engineering.md), [discrete circuits](discrete-circuit-design.md) and [GPIO/expansion](gpio-and-expansion.md).

## Completed-device guides

Use `search_finished_devices` and `get_device_guide` for exact-variant identification, existing firmware, first use and programming. Documentary guides are not physical tests or GPIO profiles. Confirm the exact unit before wiring or uploading.

| ID | Model | SKU / revision scope |
|---|---|---|
| arduino-uno-r4-wifi-abx00087 | Arduino UNO R4 WiFi | ABX00087 |
| bbc-microbit-v22x | BBC micro:bit V2.2x | V2.2x |
| lilygo-t-deck-original | LILYGO T-Deck (original) | Original T-Deck; excludes T-Deck-Plus, Pro and MAX; RF option/revision must be read from the unit/order |
| m5stack-cardputer-adv-k132-adv | M5Stack Cardputer-Adv | K132-Adv |
| m5stack-cardputer-k132 | M5Stack Cardputer (original) | K132 |
| m5stack-cardputer-v11-k132-v11 | M5Stack Cardputer v1.1 | K132-V11 |
| m5stack-cores3-k128 | M5Stack CoreS3 | K128 |
| m5stack-stickc-plus2-k016-p2 | M5Stack StickC-Plus2 | K016-P2 |
| seeed-sensecap-indicator-d1 | Seeed SenseCAP Indicator D1 | D1 |
| seeed-wio-terminal | Seeed Studio Wio Terminal | Original Wio Terminal model; verify PCB revision and attached expansion accessories |

## All records

| ID | Component | Manufacturer | Entity | Category |
|---|---|---|---|---|
| max98357a | MAX98357A | Analog Devices | exact_part | audio_amplifier |
| eta6095 | ETA6095 | ETA Solutions | exact_part | battery_charger |
| eta6986 | ETA6986 | ETA Solutions | exact_part | battery_charger |
| ip2312-4v35 | IP2312-4V35 | Injoinic | exact_part | battery_charger |
| sc8815 | SC8815 | Southchip | exact_part | battery_charger |
| ti-bq24074 | BQ24074 | Texas Instruments | exact_part | battery_charger |
| tp4056 | TP4056 | Top Power ASIC | exact_part | battery_charger |
| onsemi-2n3904 | 2N3904 | onsemi | exact_part | bjt |
| hx711 | HX711 | AVIA Semiconductor | exact_part | bridge_adc |
| goodix-gt911 | GT911 | Goodix | exact_part | capacitive_touch_controller |
| quectel-ec200u | EC200U series | Quectel | family | cellular_modem |
| quectel-eg915u | EG915U series | Quectel | family | cellular_modem |
| simcom-a7670 | A7670 series | SIMCom | family | cellular_modem |
| ina219 | INA219 | Texas Instruments | exact_part | current_power_monitor |
| mcp3008-i-p | MCP3008-I/P | Microchip Technology | exact_part | data_conversion |
| arduino-uno-r4-wifi-abx00087 | Arduino UNO R4 WiFi | Arduino | development_board | development_board |
| raspberry-pi-pico | Raspberry Pi Pico | Raspberry Pi | development_board | development_board |
| inmp441 | INMP441 | TDK InvenSense | exact_part | digital_microphone |
| bbc-microbit-v22x | BBC micro:bit V2.2x | Micro:bit Educational Foundation | development_board | educational_device |
| bme280 | BME280 | Bosch Sensortec | exact_part | environmental_sensor |
| w5500 | W5500 | WIZnet | exact_part | ethernet_controller |
| w5500-io | W5500-io | WIZnet | module | ethernet_module |
| tang-nano-20k | Tang Nano 20K | Sipeed/矽速 | development_board | fpga_board |
| tang-nano-9k | Tang Nano 9K | Sipeed/矽速 | development_board | fpga_board |
| mcp23017-e-sp | MCP23017-E/SP | Microchip Technology | exact_part | gpio_expander |
| pcf8574 | PCF8574 | Texas Instruments | exact_part | gpio_expander |
| wch-ch423s | CH423S | WCH / 沁恒 | exact_part | gpio_expander |
| tca9548a | TCA9548A | Texas Instruments | exact_part | i2c_switch |
| m5stack-cores3-k128 | M5Stack CoreS3 | M5Stack | development_board | integrated_controller |
| m5stack-stickc-plus2-k016-p2 | M5Stack StickC-Plus2 | M5Stack | development_board | integrated_controller |
| seeed-sensecap-indicator-d1 | Seeed SenseCAP Indicator D1 | Seeed Studio | development_board | integrated_controller |
| seeed-wio-terminal | Seeed Studio Wio Terminal | Seeed Studio | development_board | integrated_controller |
| max485 | MAX485 | Analog Devices | exact_part | interface_transceiver |
| tcan332 | TCAN332 | Texas Instruments | exact_part | interface_transceiver |
| thvd1450 | THVD1450 | Texas Instruments | exact_part | interface_transceiver |
| iso7721 | ISO7721 | Texas Instruments | exact_part | isolation |
| tlc5947 | TLC5947 | Texas Instruments | exact_part | led_driver |
| tca9406 | TCA9406 | Texas Instruments | exact_part | level_translator |
| sn74hc595n | SN74HC595N | Texas Instruments | exact_part | logic |
| sn74hct595pw | SN74HCT595PW | Texas Instruments | exact_part | logic |
| uln2003a | ULN2003A | Texas Instruments | exact_part | low_side_driver |
| as5600 | AS5600 | ams OSRAM | exact_part | magnetic_angle_sensor |
| magntek-mt6701 | MT6701 | MagnTek | exact_part | magnetic_angle_sensor |
| fm24c02b | FM24C02B | Fudan Microelectronics/复旦微 | family | memory |
| fm24c256a | FM24C256A | Fudan Microelectronics/复旦微 | family | memory |
| fm25640 | FM25640 | Fudan Microelectronics/复旦微 | family | memory |
| gd25q64e | GD25Q64E | GigaDevice/兆易创新 | family | memory |
| xt25f64fssigt | XT25F64FSSIGT | XTX/芯天下 | exact_part | memory |
| at32f403a | AT32F403A | Artery/雅特力 | family | microcontroller |
| at32f415 | AT32F415 | Artery/雅特力 | family | microcontroller |
| ch32v003 | CH32V003 | WCH / 沁恒 | family | microcontroller |
| ch32v203 | CH32V203 | WCH / 沁恒 | family | microcontroller |
| ch32x035 | CH32X035 | WCH / 沁恒 | family | microcontroller |
| esp32-p4 | ESP32-P4 | Espressif/乐鑫 | family | microcontroller |
| gd32e230k8t6 | GD32E230K8T6 | GigaDevice/兆易创新 | exact_part | microcontroller |
| gd32f303 | GD32F303 | GigaDevice/兆易创新 | family | microcontroller |
| gd32vf103cbt6 | GD32VF103CBT6 | GigaDevice/兆易创新 | exact_part | microcontroller |
| hc32l110 | HC32L110 | Xiaohua Semiconductor/小华 (HDSC ecosystem) | family | microcontroller |
| mm32f003 | MM32F003 | MindMotion/灵动微 | family | microcontroller |
| mm32f3270 | MM32F3270 | MindMotion/灵动微 | family | microcontroller |
| n32g031 | N32G031 | Nations Technologies/国民技术 | family | microcontroller |
| n32g455 | N32G455 | Nations Technologies/国民技术 | family | microcontroller |
| pms150c | PMS150C | PADAUK/应广 | family | microcontroller |
| py32f002bw15u7 | PY32F002BW15U7 | Puya/普冉 | exact_part | microcontroller |
| py32f003 | PY32F003 | Puya/普冉 | family | microcontroller |
| py32f030 | PY32F030 | Puya/普冉 | family | microcontroller |
| rp2040 | RP2040 | Raspberry Pi | exact_part | microcontroller |
| stc8h8k64u | STC8H8K64U | STCmicro/宏晶 | family | microcontroller |
| stm32g031k8 | STM32G031K8 | STMicroelectronics | family | microcontroller |
| w806 | W806 | WinnerMicro/联盛德 | family | microcontroller |
| drv8833 | DRV8833 | Texas Instruments | exact_part | motor_driver |
| eg2133 | EG2133 | EG Micro | exact_part | motor_driver |
| fd6288 | FD6288 | Fortior Technology | exact_part | motor_driver |
| tb6612fng | TB6612FNG | Toshiba | exact_part | motor_driver |
| ti-drv8701 | DRV8701 | Texas Instruments | exact_part | motor_gate_driver |
| aos-ao3400a | AO3400A | Alpha & Omega Semiconductor | exact_part | nmos |
| onsemi-bss138 | BSS138 | onsemi | exact_part | nmos |
| ssd1306 | SSD1306 | Solomon Systech | exact_part | oled_controller |
| ti-opa320 | OPA320 | Texas Instruments | exact_part | operational_amplifier |
| aos-ao3401a | AO3401A | Alpha & Omega Semiconductor | exact_part | pmos |
| lilygo-t-deck-original | LILYGO T-Deck (original) | LILYGO | development_board | portable_computer |
| m5stack-cardputer-adv-k132-adv | M5Stack Cardputer-Adv | M5Stack | development_board | portable_computer |
| m5stack-cardputer-k132 | M5Stack Cardputer (original) | M5Stack | development_board | portable_computer |
| m5stack-cardputer-v11-k132-v11 | M5Stack Cardputer v1.1 | M5Stack | development_board | portable_computer |
| ip5306-family | IP5306 family | Injoinic | family | power_management |
| tps2113a | TPS2113A | Texas Instruments | exact_part | power_management |
| tps22918 | TPS22918 | Texas Instruments | exact_part | power_management |
| ads1115 | ADS1115 | Texas Instruments | exact_part | precision_adc |
| hlk-ld2410b | HLK-LD2410B | Hi-Link / 海凌科 | module | presence_radar |
| hlk-ld2410c | HLK-LD2410C | Hi-Link / 海凌科 | module | presence_radar |
| hlk-ld2412 | HLK-LD2412 | Hi-Link / 海凌科 | module | presence_radar |
| hlk-ld2420 | HLK-LD2420 | Hi-Link / 海凌科 | module | presence_radar |
| bq2970-family | BQ2970 / BQ297xx | Texas Instruments | family | protection |
| tpd2eusb30 | TPD2EUSB30 | Texas Instruments | exact_part | protection |
| pca9685 | PCA9685 | NXP | exact_part | pwm_controller |
| ai-m61-32s | Ai-M61-32S | Ai-Thinker / 安信可 | module | radio_module |
| ai-m62-12f | Ai-M62-12F | Ai-Thinker / 安信可 | module | radio_module |
| ai-wb2-12f | Ai-WB2-12F | Ai-Thinker / 安信可 | module | radio_module |
| esp-01s | ESP-01S | Ai-Thinker / 安信可 | module | radio_module |
| esp-12f | ESP-12F | Ai-Thinker / 安信可 | module | radio_module |
| esp32-wroom-32e | ESP32-WROOM-32E | Espressif/乐鑫 | module | radio_module |
| ds3231 | DS3231 | Analog Devices | exact_part | real_time_clock |
| ti-sn74lvc1g17 | SN74LVC1G17 | Texas Instruments | exact_part | schmitt_buffer |
| ci1302 | CI1302 | Chipintelli/启英泰伦 | family | speech_soc |
| tmc2209 | TMC2209 | Analog Devices | exact_part | stepper_driver |
| ai-thinker-ra-02 | Ra-02 | Ai-Thinker / 安信可 | module | subghz_radio |
| ebyte-e22-900m22s | E22-900M22S | Ebyte | module | subghz_radio |
| ebyte-e22-900t22d | E22-900T22D | Ebyte | module | subghz_uart_modem |
| ebyte-e220-900t22d | E220-900T22D | Ebyte | module | subghz_uart_modem |
| aht20 | AHT20 | Aosong / ASAIR | exact_part | temperature_humidity |
| am2302 | AM2302 | Aosong / ASAIR | module | temperature_humidity |
| dht20 | DHT20 | Aosong / ASAIR | exact_part | temperature_humidity |
| sht40 | SHT40 | Sensirion | exact_part | temperature_humidity |
| ds18b20 | DS18B20 | Analog Devices | exact_part | temperature_sensor |
| st7789v | ST7789V | Sitronix | exact_part | tft_controller |
| vl53l0x | VL53L0X | STMicroelectronics | exact_part | time_of_flight |
| hlk-ld2450 | HLK-LD2450 | Hi-Link / 海凌科 | module | tracking_radar |
| ch340-family | CH340 family | WCH / 沁恒 | family | usb_bridge |
| ch343-family | CH343 family | WCH / 沁恒 | family | usb_bridge |
| ch9102-family | CH9102 family | WCH / 沁恒 | family | usb_bridge |
| cp2102n-family | CP2102N | Silicon Labs | family | usb_bridge |
| ch224-family | CH224 family including CH224K | WCH / 沁恒 | family | usb_pd_controller |
| tusb320lai | TUSB320LAI | Texas Instruments | exact_part | usb_typec_controller |
| maixcam2 | MaixCAM2 | Sipeed/矽速 | development_board | vision_board |
| hlk-v20 | HLK-V20 | Hi-Link / 海凌科 | module | voice_module |
| vc-02 | VC-02 | Ai-Thinker / 安信可 | module | voice_module |
| ap2112-family | AP2112 | Diodes Incorporated | family | voltage_regulator |
| me6211-family | ME6211 family | Nanjing Microne (Micro One) | family | voltage_regulator |
| mp1584 | MP1584 | Monolithic Power Systems | exact_part | voltage_regulator |
| sc8721a | SC8721A | Southchip | exact_part | voltage_regulator |
| sgm2019-family | SGM2019 | SGMICRO | family | voltage_regulator |
| sgm2036s-family | SGM2036S | SGMICRO | family | voltage_regulator |
| sgm62110 | SGM62110 | SGMICRO | exact_part | voltage_regulator |
| sy8089a1aac | SY8089A1AAC | Silergy | exact_part | voltage_regulator |
| xl1509-family | XL1509 | XLSEMI | family | voltage_regulator |
| xl1509s-family | XL1509S | XLSEMI | family | voltage_regulator |
| xl4015 | XL4015 | XLSEMI | exact_part | voltage_regulator |
| ai-thinker-ai-m62 | Ai-M62 series | Ai-Thinker / 安信可 | family | wifi_bluetooth_module |
| bk7231n | BK7231N | Beken/博通集成 | family | wireless_soc |
| bl602 | BL602 | Bouffalo Lab/博流 | family | wireless_soc |
| bl616 | BL616 | Bouffalo Lab/博流 | family | wireless_soc |
| ch582m | CH582M | WCH / 沁恒 | exact_part | wireless_soc |
| ch583m | CH583M | WCH / 沁恒 | exact_part | wireless_soc |
| esp32-c3 | ESP32-C3 | Espressif/乐鑫 | family | wireless_soc |
| esp32-c6 | ESP32-C6 | Espressif/乐鑫 | family | wireless_soc |
| esp32-h2 | ESP32-H2 | Espressif/乐鑫 | family | wireless_soc |
| esp32-s3 | ESP32-S3 | Espressif/乐鑫 | family | wireless_soc |
| nrf52840 | nRF52840 | Nordic Semiconductor | family | wireless_soc |
| w800 | W800 | WinnerMicro/联盛德 | family | wireless_soc |

## Evidence retrieval

Counts below are source references attached to component records; repeated URLs can appear in several records. Reading a product page does not establish every electrical detail.

| Retrieval state | References |
|---|---|
| blocked | 2 |
| document_excerpt_read | 5 |
| document_text_read | 52 |
| page_read | 112 |
| search_index_only | 11 |
| supplier_listing_read | 2 |

9 current records have only indexed/blocked access. Supplier-only evidence is separately qualified. The [catalogue audit](../data/catalog-audit.json) checks the original 139-record seed structurally and samples named claims, not every field or added device. Source access does not establish complete electrical verification; market availability remains unchecked.
