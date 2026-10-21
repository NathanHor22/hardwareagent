# Sensors, modules, interfaces and physical parts

Reviewed 2026-10-21. Companion: `data/sensors-modules.json`.

This is a curated retrieval seed: 39 records and eight conditional connection patterns. The DRV8833 record is consolidated in power-interfaces.json and remains referenced by these patterns. It is not an inventory of the entire market or a pin-accurate design library. Manufacturer documentation establishes the listed identity and selected properties; it does not establish that a marketplace board is genuine or electrically identical. Stock, current prices, lead times and orderability were not checked.

## Evidence and exact identity

The agent should resolve four separate objects: silicon part, module, carrier board and complete product. An SSD1306 controller does not identify a particular OLED; ST7789V does not identify a panel FPC; a MAX98357A chip does not identify an amplifier breakout's header; a 5 V module supply does not imply 5 V logic.

Store the full manufacturer number, suffix, package, hardware revision, firmware revision, supplier SKU and board schematic separately. Preserve a claim's source and date. When a source is a selector page, fetch the exact datasheet before proposing physical pin numbers. All JSON entries retain `pinout_status: datasheet_required` deliberately.

The first practical distinction is electrical domain. Hi-Link's LD2410C product lists a 5 V supply and 3.3 V serial output. The LD2420 manual instead specifies a 3.3 V typical supply. Copying wiring between those names would be an error. [LD2410C product](https://www.hlktech.com/en/Goods-239.html), [LD2420 manual](https://h.hlktech.com/download/HLK-LD2420-24G/1/HLK-LD2420%E7%94%A8%E6%88%B7%E6%89%8B%E5%86%8C%28V1.3.2%29.pdf)

Regional radio suffixes are equally consequential. For cellular parts, select the target country's operator bands, intended service, SIM and certification requirements, then choose the exact regional variant. SIMCom's A7670 product table gives different bands for C, E and SA. The EG915U hardware guide documents a 1.8 V main UART domain and dedicated radio power design. [SIMCom variants](https://cn.simcom.com/product/A7670X.html), [Quectel hardware design](https://quectel.com/content/uploads/2024/02/Quectel_EG915U_Series_Hardware_Design_V1.1.pdf)

## Chinese-market discovery

Use English part numbers and Mandarin functional terms together. These are search aliases, not claims of equivalence or stock:

| Need | Useful query additions |
|---|---|
| Presence and tracking radar | 人体存在 雷达模组, 微动检测, 多目标 轨迹 |
| Humidity / pressure / range | 温湿度传感器, 气压传感器, 激光测距 |
| Angle and weight sensing | 磁编码器, 角度传感器, 称重模块, 电桥 ADC |
| Wireless links | LoRa 无线数传, 串口透传, SPI 模组, 天线 |
| Cellular modules | 4G Cat1 模组, 全网通, 开发板, 核心板 |
| Audio | I2S 麦克风, 数字功放, 喇叭, 音频编解码 |
| Displays and touch | OLED 显示屏, TFT 液晶, 电容触摸, FPC 定义 |
| Drivers | 电机驱动, 步进驱动, 舵机控制, 继电器 驱动 |
| Documents | 规格书, 数据手册, 原理图, 参考设计, 封装, 引脚定义 |
| Purchasing detail | 原装, 替代料, 批次, 现货, 最小起订量 |

A listing's “全网通” or “兼容” is a lead for investigation. Confirm bands, pin mapping, voltage and firmware from primary documents. Ebyte's SPI M-series and UART T-series are different integration choices; a LoRa radio is not automatically a LoRaWAN endpoint. Ai-Thinker's Ra-02 page explicitly describes the radio chip and SPI control. [Ebyte SPI module](https://www.cdebyte.com/products/E22-900M22S/7), [Ebyte UART module](https://www.cdebyte.com/products/E220-900T22D), [Ra-02](https://en.ai-thinker.com/pro_view-57.html)

Discover through manufacturer sites and their linked official stores, then structured distributors such as LCSC, followed by Taobao/Tmall, 1688, AliExpress or specialist module shops for exact variants. Treat the last group as candidate discovery until the actual seller's SKU, photos, specifications and documents are captured. No account access, purchases or scraping were performed for this seed. Channel suggestions in JSON are search targets, not verified listings.

Prefer manufacturer identity and revision plus a traceable supplier over a sales title. Record substitutions as new records with differences; do not silently overwrite a known part. A distributor-hosted manufacturer PDF remains distinguishable from a distributor's own specification table. HX711 uses an AVIA manufacturer document hosted by SparkFun; CH423S presently has supplier-level evidence in this seed.

## Physical parts taxonomy to add next

These are engineering categories and required selection fields, not invented universal SKUs. The agent should request or derive the missing values, then retrieve exact manufacturer parts.

| Category | Minimum data before selection or connection |
|---|---|
| Fixed resistors / resistor arrays | Resistance, tolerance, power, voltage, temperature coefficient, size and array circuit |
| Potentiometers / trimmers | Total resistance, taper, shaft/mechanics, power, wiper wiring |
| Ceramic capacitors | Capacitance, dielectric, voltage, effective capacitance at DC bias, package |
| Electrolytic / polymer capacitors | Polarity, voltage, ESR, ripple current, temperature and lifetime |
| Inductors | Inductance, saturation current, RMS current, DCR, shielding and dimensions |
| Ferrite beads / common-mode chokes | Impedance versus frequency, current, DCR and intended filtering mode |
| Rectifier / Schottky diodes | Forward drop at current, reverse voltage, leakage, thermal limit and orientation |
| TVS / ESD protection | Working and clamping voltage, pulse rating, capacitance and return path |
| LEDs / laser modules | Current, forward voltage, wavelength, drive circuit and module-specific supply |
| MOSFETs | RDS(on) at actual gate voltage, VDS, gate charge, SOA and pinout |
| BJTs / Darlington arrays | Current, voltage, drive current, saturation loss and total package heat |
| Op amps / comparators | Supply, common-mode range, output swing, bandwidth, stability and input protection |
| References / shunt monitors | Accuracy, drift, loading, shunt loss, common-mode range and calibration |
| Crystals / oscillators | Frequency, load capacitance or output levels, startup and layout |
| Mechanical buttons / encoders | Contact arrangement, debounce, pull-up, rated voltage/current and mounting |
| Relays / contactors | Coil voltage/current, suppression, contact load and isolation geometry |
| Solenoids / brushed motors | Operating and stall current, inductance, reversal/braking, driver and supply |
| Steppers / servo actuators | Coil arrangement or signal protocol, torque, current/voltage, feedback and mechanics |
| Fans / pumps | Supply, startup current, tach/control signals, polarity and connector order |
| Load cells / bridge sensors | Sensitivity in mV/V, excitation, bridge wiring, range and mounting |
| Piezo buzzers / speakers | Active versus passive, impedance, power, frequency and suitable driver |
| Wire-to-board connectors | Exact series, pitch, poles, locking, orientation, terminal and wire gauge |
| Headers / sockets / test points | Pitch, row count, mating depth, current and mechanical retention |
| FPC / FFC connectors | Pitch, pin count, contact side, cable thickness, locking and pin-one view |
| RF connectors / coax / antennas | Series, male/female contact, impedance, frequency, cable loss and matching |
| Screw / spring terminals | Pitch, current/voltage, wire area, strip length, torque and access |
| USB / Ethernet / other high-speed connectors | Exact pinout, shield/ground strategy, ESD, signal integrity and mechanical drawing |
| Battery holders / cable assemblies | Cell chemistry, polarity, ratings, mating connector and continuity-verified wiring |
| Prototyping boards / jumpers | Rail continuity, strip pattern, pitch, conductor size and current budget |
| Thermal / mechanical items | Heatsinks, pads, mounting holes, standoffs, insulation and enclosure clearance |

A connector is a matched system of header, housing and contacts. JST PH, XH and GH documentation has separate mechanical drawings and part-number combinations; pitch alone is insufficient. Examples in these official documents are PH 2.0 mm, XH 2.5 mm and GH 1.25 mm. Confirm mounting-view versus mating-view numbering and cable continuity before applying power. A marketplace “JST” label does not identify a series or prove mating compatibility. [PH](https://www.jst-mfg.com/product/pdf/eng/ePH.pdf), [XH](https://www.jst-mfg.com/product/pdf/eng/eXH.pdf), [GH](https://www.jst-mfg.com/product/pdf/eng/eGH.pdf)

For I2C, calculate pull-ups from voltage, sink-current capability, rise-time requirement and bus capacitance. Existing pull-ups on several breakouts combine in parallel. A fixed “always use 4.7 kΩ” rule is inadequate. [TI pull-up calculation](https://www.ti.com/lit/an/slva689/slva689.pdf)

## Connection and camera policy

A connection plan should be an explicit netlist with named logical signals, electrical domains, support components and validation steps. The eight seed patterns are conditional logical patterns, not physical-board instructions. Before generating wires or a schematic, resolve each endpoint to the exact pin or pad from a matching datasheet and board drawing.

For the webcam phase, store candidate identity separately from confirmed inventory. Capture context, close-ups of both board faces, legible markings and a scale reference. The camera can suggest a category or candidate part from package, connectors and text. It cannot establish resistor value from an unmarked SMD package, authenticate silicon, see hidden copper routing, or establish cable polarity from insulation color.

Require confirmation when markings or revision cannot be read. Use user-supplied purchase history, seller SKU, schematic, an I2C identity register or continuity measurement as additional evidence. A photo request should identify the missing evidence: “rear silkscreen around power pins” is more useful than a generic confidence percentage. Unpowered inspection should precede a new connection; measurements should report what was actually observed.

Missing evidence is a retrieval task. If a source is unavailable, log the missing document and leave the value unknown. Do not fill typical-looking pinouts, maximum ratings or cross-compatible substitutions from visual similarity. Pin numbers, logic tolerance and current limits must remain blocked until evidence resolves them.

## Source register

The following URLs were opened during this research. They support the limited claims identified in the JSON; they are not all complete design guides. Individual records identify the applicable source and evidence type.

- [Hi-Link 24 GHz radar selection guide](https://www.hlktech.com/NewsInfo-276.html) — manufacturer reference.
- [Hi-Link LD2410C product](https://www.hlktech.com/en/Goods-239.html) — manufacturer product.
- [Hi-Link LD2420 user manual V1.3.2](https://h.hlktech.com/download/HLK-LD2420-24G/1/HLK-LD2420%E7%94%A8%E6%88%B7%E6%89%8B%E5%86%8C%28V1.3.2%29.pdf) — manufacturer datasheet.
- [Hi-Link LD2412 product and pin definitions](https://www.hlktech.net/index.php?cateid=755&id=1076) — manufacturer product.
- [Aosong AHT20 manual B2](https://www.aosong.com/userfiles/files/media/AHT20%E4%BA%A7%E5%93%81%E8%A7%84%E6%A0%BC%E4%B9%A6%28%E4%B8%AD%E6%96%87%E7%89%88%29%20B2-0630.pdf) — manufacturer datasheet.
- [Aosong DHT20 datasheet A3 2024-09](https://www.aosong.com/userfiles/files/media/DHT20%E4%BA%A7%E5%93%81%E8%A7%84%E6%A0%BC%E4%B9%A6%28%E4%B8%AD%E6%96%87%E7%89%88%29%20A3-202409.pdf) — manufacturer datasheet.
- [Aosong AM2302 technical manual](https://www.aosong.com/uploadfiles/2025/04/20250417105409216.pdf) — manufacturer datasheet.
- [Sensirion SHT40 product](https://sensirion.com/products/catalog/SHT40) — manufacturer product.
- [Bosch Sensortec BME280 product](https://www.bosch-sensortec.com/en/products/environmental-sensors/humidity-sensors-bme280) — manufacturer product.
- [ST VL53L0X datasheet](https://www.st.com/resource/datasheet/vl53l0x.pdf) — manufacturer datasheet.
- [WIZnet W5500 overview](https://docs.wiznet.io/Product/Chip/Ethernet/W5500?module=hat) — manufacturer reference.
- [WIZnet W5500-io reference](https://docs.wiznet.io/Product/ioModule/W5500-io) — manufacturer reference.
- [Quectel EC200U developer product page](https://developer.quectel.com/modules-cat/ec200u-series) — manufacturer product.
- [Quectel EG915U developer product page](https://developer.quectel.com/en/modules-cat/eg915u-series) — manufacturer product.
- [Quectel EG915U hardware design V1.1](https://quectel.com/content/uploads/2024/02/Quectel_EG915U_Series_Hardware_Design_V1.1.pdf) — manufacturer datasheet.
- [SIMCom A7670X product and regional variants](https://cn.simcom.com/product/A7670X.html) — manufacturer product.
- [Ebyte E22-900M22S product and series table](https://www.cdebyte.com/products/E22-900M22S/7) — manufacturer product.
- [Ebyte E22-900T22D product](https://www.cdebyte.com/products/E22-900T22D) — manufacturer product.
- [Ebyte E220-900T22D product](https://www.cdebyte.com/products/E220-900T22D) — manufacturer product.
- [Ai-Thinker Ra-02 product and FAQ](https://en.ai-thinker.com/pro_view-57.html) — manufacturer product.
- [Ai-Thinker Ai-M62 series documentation](https://docs.ai-thinker.com/en/ai_m62/) — manufacturer reference.
- [MagnTek MT6701 datasheet revision 1.8](https://www.magntek.com.cn/upload/pdf/202407/MT6701_Rev.1.8.pdf) — manufacturer datasheet.
- [ams AS5600 adapter board operation manual](https://look.ams-osram.com/m/4f8342513a447495/original/AS5600_UG000254_2-00.pdf) — manufacturer reference.
- [AVIA HX711 datasheet, manufacturer document hosted by SparkFun](https://cdn.sparkfun.com/datasheets/Sensors/ForceFlex/hx711_english.pdf) — manufacturer datasheet.
- [Texas Instruments ADS1115 product](https://www.ti.com/product/ADS1115) — manufacturer product.
- [Texas Instruments ADS111x datasheet revision E](https://www.ti.com/lit/ds/symlink/ads1115.pdf) — manufacturer datasheet.
- [Texas Instruments INA219 product](https://www.ti.com/product/INA219) — manufacturer product.
- [Texas Instruments INA219 datasheet revision G](https://www.ti.com/lit/ds/symlink/ina219.pdf) — manufacturer datasheet.
- [Solomon Systech product selector, SSD1306](https://www.solomon-systech.com/product-search) — manufacturer product.
- [Sitronix AIoT display driver selector](https://www.sitronix.com.tw/tw/products-service/aiot-device-ddi/) — manufacturer product.
- [Goodix touch screen controller selector](https://www.goodix.com/en/product/touch/touch_screen_controller) — manufacturer product.
- [Analog Devices MAX98357A product](https://www.analog.com/en/products/max98357a.html) — manufacturer product.
- [Analog Devices MAX98357A/MAX98357B datasheet](https://www.analog.com/media/en/technical-documentation/data-sheets/MAX98357A-MAX98357B.pdf) — manufacturer datasheet.
- [TDK InvenSense INMP441 datasheet](https://product.tdk.com/system/files/dam/doc/product/sw_piezo/mic/mems-mic/data_sheet/inmp441.pdf) — manufacturer datasheet.
- [LCSC CH423S C111663 listing](https://www.lcsc.com/product-detail/I-O-Expanders_WCH-Jiangsu-Qin-Heng-CH423S_C111663.html) — supplier listing.
- [NXP PCA9685 datasheet revision 4](https://www.nxp.com/docs/en/data-sheet/PCA9685.pdf) — manufacturer datasheet.
- [Texas Instruments PCF8574 product](https://www.ti.com/product/PCF8574) — manufacturer product.
- [Texas Instruments TCA9548A product](https://www.ti.com/product/TCA9548A) — manufacturer product.
- [Texas Instruments DRV8833 product](https://www.ti.com/product/DRV8833) — manufacturer product.
- [Texas Instruments DRV8833 datasheet revision E](https://www.ti.com/lit/ds/symlink/drv8833.pdf) — manufacturer datasheet.
- [Analog Devices TMC2209 product](https://www.analog.com/en/products/tmc2209.html) — manufacturer product.
- [Texas Instruments ULN2003A product](https://www.ti.com/product/ULN2003A) — manufacturer product.
- [Analog Devices DS18B20 datasheet](https://www.analog.com/media/en/technical-documentation/data-sheets/DS18B20.pdf) — manufacturer datasheet.
- [Analog Devices DS3231 product](https://www.analog.com/en/products/ds3231.html) — manufacturer product.

- [Bosch Sensortec BME280 datasheet revision 1.24](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bme280-ds002.pdf) — manufacturer datasheet.
- [Hi-Link LD2410B feature and interface update](https://www.hlktech.com/en/NewsInfo-356.html) — manufacturer reference.
- [Hi-Link LD2450 manufacturer manual (URL V1.02; internal cover V1.01, 2025-10-15)](https://r0.hlktech.com/download/HLK-LD2450-24G/1/HLK%20LD2450%201T2R%E8%BF%90%E5%8A%A8%E7%9B%AE%E6%A0%87%E6%A3%80%E6%B5%8B%E8%BF%BD%E8%B8%AA%E6%A8%A1%E7%BB%84%E8%AF%B4%E6%98%8E%E4%B9%A6%20V1.02%20.pdf) — manufacturer datasheet.
