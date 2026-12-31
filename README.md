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

## UFS resources

The [UniXNU UFS inventory](https://unixnu.com/porting/ufs#hardware-inventory) starts with the platform description. The resource values in `sm8975-ufs.dtsi` were compared with the four Art and ArtP base DTBs in each of two [Madrid firmware sets](https://github.com/Logic-Studio/UniXNU-madrid/blob/2fafaf9cacec47562539fab3d05441eecd2258cd/evidence/firmware.json). The comparison uses base DTBs before any board overlay. It resolves each phandle to its provider and preserves the order of clock names and arguments.

| Stock resource | Shared description |
| --- | --- |
| Host and PHY | `ufshc@1d84000` with std, MCQ and ICE windows, `ufsphy_mem@1d80000` as `phy@1d80000`, two lanes per direction |
| Clock and power | GCC, TCSR, RPMh driver 2 and three fixed symbol clock placeholders. The 1000 Hz entries are stock declarations. Actual link rates are unknown. |
| DMA | Coherent host and apps SMMU, IOMMU cells `0x60 0`. No physical reservation is inferred from an IOVA. |
| Interrupts | GIC extended SPI index `0x149`, flags 4. The separate ITS device ID is `0x60`. The GIC child mapping covers only the ITS identity window. |

Both clock lists have nine entries. The PHY reset originates at the host. A board must describe its own controller reset, PHY compatible, pin and regulator wiring. All added nodes are disabled and excluded from the ADT. The inventory does not establish a running link, completed reads or root authentication.

The check uses the libfdt library shipped with dtc. CI compares 65 normalized fields against the digest shared by the eight original bases. To compare the individual fields directly, pass local base files to `python3 tools/check.py --base <base0.dtb> <base1.dtb> ...`. Verify the input hashes with the firmware evidence first. No target connection or firmware download is required for the regular check.

## RPMh vote encoding

`kits/Sm8975Platform/Rpmh.c` looks up a named resource in a copy of the AOP command database and encodes regulator votes. It has no register access, no allocation and no board data. Nothing in this repository calls it yet and it is not listed in `soc.toml`. The next layer has to own the RSC, submit each result as one ordered request and handle completion.

- A lookup fails on a truncated table, a repeated name, a misaligned address, an address that disagrees with its slave record or an ambiguous ARC level list.
- A voltage outside the board limits is refused. Enabling sends voltage, then mode, then enable. Boards must supply the limits and the regulator family for each rail.
- An ARC request selects the lowest sufficient level. It fails above the highest listed level instead of lowering the request.

The database layout, register offsets and mode numbers were checked against the public [SM8975 kernel source](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8975/tree/oneplus/sm8975_c_17.0_oneplus_16). The implementation is independent. Run `python3 tests/test_rpmh.py -v` with Clang and LLVM on PATH. It compares the kit with a separate Python model on synthetic databases under ASan and UBSan, then cross-compiles the arm64e object. No vote has been sent to hardware.
