# UniXNU-sm8975-common

Qualcomm SM8975 (Art / ArtP) platform descriptions for UniXNU Format 2, v0.0.2. Host validation only. No firmware, XNU patches, boot image or qualified device support.

The common include describes eight CPU affinities, PSCI, the 19.2 MHz timer, GICv3, SMMUs, UFS, USB, PCIe, GENI buses, TLMM, SPMI, display and GPU resources. A board enables its boot CPU and supplies its own memory and wiring. All peripheral controllers start disabled. The common tree intentionally omits RAM, redistributor stride and any fixed GPU ID.

| Optional include | MSM ID | Revision | GPU chip ID |
| --- | --- | --- | --- |
| art-v1.dtsi | 0x2c3 | 0x10000 | 0x44051400 |
| art-v2.dtsi | 0x2c3 | 0x20000 | 0x44051401 |
| artp-v1.dtsi | 0x2c4 | 0x10000 | 0x44051400 |
| artp-v2.dtsi | 0x2c4 | 0x20000 | 0x44051401 |

Include sm8975.dtsi first. Select at most one revision after identifying the running hardware. Keep the generic tree for unknown revisions. Controller addresses are physical reg cells from [Madrid hardware evidence](https://github.com/Logic-Studio/UniXNU-madrid/tree/65bd9ac63e96f59d4fcdb01adb68fec0aa5258a7/evidence). Additional I²C and SPMI bus resources were compared across the eight merged FDTs. The tree is a projection for UniXNU, without Linux clock, power and pin initialization. No direct register access is implemented.

Run `python3 tools/check.py` with Python 3.12 and dtc on PATH. The [Madrid port](https://github.com/Logic-Studio/UniXNU-madrid) additionally checks the compiled resources and the upstream ADT conversion. See [SoC support](https://unixnu.com/porting/soc-support).
