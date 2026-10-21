# Power and interfaces: research notes

Reviewed 2026-10-21. The accompanying JSON contains 37 component/family records and eight logical connection patterns. It is a curated discovery and design-reference seed. It is not an exhaustive market inventory, approved BOM, validated circuit library, or image-recognition training dataset.

## What this collection covers

China-oriented discovery includes WCH/Qinheng, Microne/Micro One, XLSEMI, Silergy, SGMICRO, Southchip, ETA Solutions, Injoinic, Top Power, Fortior and EG Micro. Global reference parts provide comparison points for CAN, RS-485, H-bridges, rail selection, single-cell protection, digital isolation, LED current sinks and ESD protection.

Parts, families and carrier boards are different entities. No unnamed marketplace board is treated as a manufacturer's approved module. Search terms and sourcing channels are discovery suggestions; inventory and prices were not checked for purchasing.

## Engineering distinctions the agent must preserve

- **Regulator topology:** a buck converter needs input headroom; a buck-boost can regulate through an input/output crossover. Neither function alone establishes a battery charging algorithm. See [Southchip SC8815](https://www.southchip.com/product/SC8815) and [SGM62110](https://www.sg-micro.com/product/SGM62110).
- **Charger versus protector:** a charger regulates a charging profile; a protection controller disconnects fault current through FETs. Cell chemistry, series count, termination voltage and permissible charge current must be explicit. The TP4056 manufacturer's catalogue identifies a single-cell linear charger, while the BQ297xx datasheet describes protection and external FET selection. See [Top Power catalogue](https://toppwr.com/eproduct/) and [BQ297xx datasheet](https://www.ti.com/lit/ds/symlink/bq2970.pdf).
- **Type-C versus PD:** attachment and advertised-current detection are distinct from negotiated PD voltage. CH224 is a family; newer family-wide features must not be projected onto an older CH224K. See [WCH selection](https://www.wch-ic.com/products/productsCenter/mcuInterface?categoryId=1) and [TUSB320LAI](https://www.ti.com/product/TUSB320LAI).
- **Gate driver versus motor power stage:** Fortior FD6288 and EG2133 drive external switching devices. Their gate-drive current does not specify motor current. Gate polarity, bootstrap operation, deadtime, external FETs and current sensing require full design work. See [FD6288](https://fortiortech.com/en/product/hvic/hvic/fd6288) and [EG2133](https://egmicro.com/products/detail/?lang=zh&name=EG2133).
- **Rating versus operating condition:** the TB6612FNG datasheet separates absolute limits from its operating range. DRV8833 continuous current varies with package. A carrier PCB can impose further limits. See [TB6612FNG datasheet](https://toshiba.semicon-storage.com/info/docget.jsp?did=10660&prodName=TB6612FNG) and [DRV8833](https://www.ti.com/product/DRV8833).
- **Names and suffixes:** XL1509 and XL1509S have different cited input limits; MPS means Monolithic Power Systems, which is distinct from MaxLinear and XLSEMI. A module named after an IC has additional component, routing and thermal constraints. See [XL1509](https://www.xlsemi.com/datasheet/XL1509-CN.pdf), [XL1509S](https://www.xlsemi.com/datasheet/XL1509S-EN.pdf) and [MP1584](https://www.monolithicpower.com/en/products/power-management/switching-converters-controllers/step-down-buck/converters/mp1584.html).
- **Lifecycle:** SGM2019 and MP1584 official pages identify them as not recommended for new designs. Keep them useful for identification and legacy support while evaluating current alternatives. See [SGM2019](https://www.sg-micro.com/product/SGM2019).

## Chinese discovery vocabulary

Search an exact MPN first, then add the relevant term. Translate the application and part category as well as the MPN.

| Search phrase | Meaning or intended use |
|---|---|
| 数据手册 / 规格书 | Datasheet / specification |
| 原厂 / 原装 / 授权代理 | Manufacturer / claimed original / authorized distributor |
| 丝印 / 顶标 / 封装 | Top marking / package identification |
| 参考设计 / 典型应用 / 应用笔记 | Reference design / typical application / application note |
| 评估板 / 开发板 / 模块 | Evaluation board / development board / module |
| 降压 / 升压 / 升降压 | Buck / boost / buck-boost |
| 同步整流 / 线性稳压 / 低压差 | Synchronous rectification / linear regulation / LDO |
| 充电管理 / 单节锂电 / 电池保护 | Charger management / single-cell lithium battery / battery protection |
| 负载开关 / 电源路径 / 电源切换 | Load switch / power path / power-source switching |
| 诱骗 / 快充协议 / 受电端 | Marketplace PD trigger / fast-charge protocol / power sink |
| 串口 / 收发器 / 电平转换 | UART / transceiver / level shifting |
| 栅极驱动 / 半桥 / 三相无刷 | Gate driver / half bridge / three-phase BLDC |
| 恒流驱动 / 静态电流 / 热阻 | Constant-current driver / quiescent current / thermal resistance |

A seller's use of 原装 is a claim, not proof of authenticity. Compatibility, cloning and counterfeiting are different issues. No generic board or particular seller was declared counterfeit in this research.

## Source quality and gaps

Every source URL in the JSON was opened during research. Some sites required JavaScript or timed out on direct fetch; their manufacturer-indexed search excerpts were read instead. These limitations are retained in relevant source support descriptions and here:

- WCH download and product pages required JavaScript. Product-selection and download descriptions were available through indexed manufacturer content. The CH224K configuration and physical pin map were not extracted. No family-wide numerical capability is assigned to CH224K.
- Microne and Silergy direct pages had retrieval failures; indexed official product tables supplied only the limited selection fields stored.
- Southchip SC8721A's indexed official brief was readable, but direct retrieval failed. The full implementation datasheet is still required.
- The Injoinic official IP5306 document was indexed but direct fetch timed out. Its record intentionally omits detailed electrical numbers and a universal I2C register map.
- IP2312-4V35 is explicitly **supplier_documented**. The accessible [LCSC listing](https://www.lcsc.com/product-detail/DC-DC-Converters_INJOINIC-IP2312-4V35_C605433.html) includes supplier-generated translation; verify the exact manufacturer's document before implementation. An unrelated distributor's contradictory description was excluded.

Published ranges in the seed are for selection. Before making a schematic, retrieve the exact order-code datasheet, distinguish recommended conditions from absolute ratings, check revision/errata, validate the symbol-to-pad mapping, and derive external components. The eight patterns contain logical signal relationships; they are not assembly-ready physical pinouts.

## Implications for later webcam identification

Record the actual specimen separately from the catalogue. Capture overall board, both sides, connector labels, IC marking, package and any revision identifier. Use these as candidate evidence. A webcam cannot establish a hidden chip's identity, resistor value, MOSFET rating, authenticity, or unseen board routing from appearance alone.

For generic TP4056, XL4015, MP1584 or MAX485-labelled boards, retain seller listing and photos as separate evidence, then inspect the actual silicon and circuit. Confirm rails and continuity with measurements before producing wiring instructions. The schema keeps every identification at requires_confirmation=true; it does not label a visual guess as a confirmed part.

