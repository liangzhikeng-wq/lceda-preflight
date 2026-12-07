# stm32 器件真机 PINMAP（dump_pins_batch.js 实测证据）

- 实测来源：嘉立创EDA 专业版 `4.1.123.e61f456f`（`HALF_OFFLINE`）一次性草稿工程 `scratch_preflight_dump2`
- 实测耗时：`5327 ms`（全批 14 颗器件，0 未找到，0 残留）

## C6186 — AMS1117-3.3

- 库里返回的名称：`AMS1117-3.3_C6186`
- Description：`输出极性:正极;工作电压:15V;输出电压:3.3V;输出电流:1A;电源纹波抑制比(PSRR):72dB@(120Hz);输出类型:固定;`
- Footprint：`be2307187fea8c2d`
- Manufacturer：`Advanced Monolithic Systems`
- Manufacturer Part：`AMS1117-3.3`
- Name：`AMS1117-3.3`
- Output Current：`1A`
- Output Voltage：`3.3V`
- Power Supply Rejection Ratio (PSRR)：`72dB@(120Hz)`
- Supplier Part：`C6186`
- Voltage - Supply：`15V`
- Voltage Dropout：`1.1V@(800mA)`
- standby current：`5mA`

| 引脚号 | 引脚名 | 所在边 | 电气方向 |
|---|---|---|---|
| 1 | GND | left | Undefined |
| 2 | VOUT | left | Undefined |
| 3 | VIN | left | Undefined |
| 4 | VOUT | right | Undefined |

## C8734 — STM32F103C8T6

- 库里返回的名称：`STM32F103C8T6`
- Description：`CPU内核:ARM Cortex-M3;CPU最大主频:72MHz;CPU位数:32 Bit;`
- Footprint：`77ed417a9448e3ea`
- Manufacturer：`ST(意法半导体)`
- Manufacturer Part：`STM32F103C8T6`
- Name：`={Manufacturer Part}`
- Supplier Part：`C8734`
- Voltage - Supply：`2V~3.6V`

| 引脚号 | 引脚名 | 所在边 | 电气方向 |
|---|---|---|---|
| 1 | VBAT | left | Undefined |
| 2 | PC13-TAMPER-RTC | left | Undefined |
| 3 | PC14-OSC32_IN | left | Undefined |
| 4 | PC15-OSC32_OUT | left | Undefined |
| 5 | PD0-OSC_IN | left | Undefined |
| 6 | PD1-OSC_OUT | left | Undefined |
| 7 | NRST | left | Undefined |
| 8 | VSSA | left | Undefined |
| 9 | VDDA | left | Undefined |
| 10 | PA0-WKUP | left | Undefined |
| 11 | PA1 | left | Undefined |
| 12 | PA2 | left | Undefined |
| 13 | PA3 | left | Undefined |
| 14 | PA4 | left | Undefined |
| 15 | PA5 | left | Undefined |
| 16 | PA6 | left | Undefined |
| 17 | PA7 | left | Undefined |
| 18 | PB0 | left | Undefined |
| 19 | PB1 | left | Undefined |
| 20 | PB2 | left | Undefined |
| 21 | PB10 | left | Undefined |
| 22 | PB11 | left | Undefined |
| 23 | VSS_1 | left | Undefined |
| 24 | VDD_1 | left | Undefined |
| 25 | PB12 | right | Undefined |
| 26 | PB13 | right | Undefined |
| 27 | PB14 | right | Undefined |
| 28 | PB15 | right | Undefined |
| 29 | PA8 | right | Undefined |
| 30 | PA9 | right | Undefined |
| 31 | PA10 | right | Undefined |
| 32 | PA11 | right | Undefined |
| 33 | PA12 | right | Undefined |
| 34 | PA13 | right | Undefined |
| 35 | VSS_2 | right | Undefined |
| 36 | VDD_2 | right | Undefined |
| 37 | PA14 | right | Undefined |
| 38 | PA15 | right | Undefined |
| 39 | PB3 | right | Undefined |
| 40 | PB4 | right | Undefined |
| 41 | PB5 | right | Undefined |
| 42 | PB6 | right | Undefined |
| 43 | PB7 | right | Undefined |
| 44 | BOOT0 | right | Undefined |
| 45 | PB8 | right | Undefined |
| 46 | PB9 | right | Undefined |
| 47 | VSS_3 | right | Undefined |
| 48 | VDD_3 | right | Undefined |

## C15849 — 1uF 电容

- 库里返回的名称：`CL10A105KB8NNNC`
- Description：`容值:1uF;精度:±10%;额定电压:50V;温度系数:X5R;`
- Footprint：`918ccf0d54c22ddc`
- Manufacturer：`SAMSUNG(三星)`
- Manufacturer Part：`CL10A105KB8NNNC`
- Name：`={Value}`
- Supplier Part：`C15849`
- Value：`1uF`
- Voltage Rating：`50V`
- 供电电压属性：**没有**（R10 的 IC 供电检查对它不生效）

| 引脚号 | 引脚名 | 所在边 | 电气方向 |
|---|---|---|---|
| 2 | 2 | right | Undefined |
| 1 | 1 | left | Undefined |

## C12674 — 8MHz 晶振

- 库里返回的名称：`X49SM8MSD2SC`
- Description：`晶振类型:贴片晶振;频率:8MHz;常温频差:±20ppm;负载电容:20pF;频率稳定度:±30ppm;`
- Footprint：`e00c8d9e2037923b`
- Frequency Stability：`±30ppm`
- Load Capacitance：`20pF`
- Manufacturer：`YXC(扬兴晶振)`
- Manufacturer Part：`X49SM8MSD2SC`
- Name：`={Value}`
- Normal temperature Frequency Tolerance：`±20ppm`
- Supplier Part：`C12674`
- Value：`8MHz`
- 供电电压属性：**没有**（R10 的 IC 供电检查对它不生效）

| 引脚号 | 引脚名 | 所在边 | 电气方向 |
|---|---|---|---|
| 1 | OSC1 | right | IN |
| 2 | OSC2 | left | IN |

## C1648 — 20pF 电容

- 库里返回的名称：`CL10C200JB8NNNC`
- Description：`容值:20pF;精度:±5%;额定电压:50V;温度系数:C0G;`
- Footprint：`918ccf0d54c22ddc`
- Manufacturer：`SAMSUNG(三星)`
- Manufacturer Part：`CL10C200JB8NNNC`
- Name：`={Value}`
- Supplier Part：`C1648`
- Value：`20pF`
- Voltage Rating：`50V`
- 供电电压属性：**没有**（R10 的 IC 供电检查对它不生效）

| 引脚号 | 引脚名 | 所在边 | 电气方向 |
|---|---|---|---|
| 1 | 1 | left | IN |
| 2 | 2 | right | IN |

## C492404 — 5P 排针 2.54mm

- 库里返回的名称：`PZ254V-11-05P`
- Current Rating：`3A`
- Description：`插针结构:1x5P;间距:2.54mm;行距:-;圆针/方针:方针;安装方式:直插;排数:单排;总PIN位数:5P;额定电流:3A;额定电压:250V;配合针长度:6.1mm;塑高:2.5mm;端接针长度:3mm;触头材质:黄铜;触头镀层:金;工作温度:-40℃~+105℃;颜色:黑色;`
- Footprint：`2f7aef3a7cf04e78`
- Manufacturer：`XFCN(兴飞)`
- Manufacturer Part：`PZ254V-11-05P`
- Name：`={Manufacturer Part}`
- Supplier Part：`C492404`
- Voltage Rating (Max)：`250V`
- 供电电压属性：**没有**（R10 的 IC 供电检查对它不生效）

| 引脚号 | 引脚名 | 所在边 | 电气方向 |
|---|---|---|---|
| 1 | 1 | left | Undefined |
| 2 | 2 | left | Undefined |
| 3 | 3 | left | Undefined |
| 4 | 4 | left | Undefined |
| 5 | 5 | left | Undefined |
