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

`kits/Sm8975Platform/Rpmh.c` looks up a named resource in a copy of the AOP command database and encodes regulator, power level and bandwidth votes. It has no register access, no allocation and no board data. Submit each result as one ordered request.

- A lookup fails on a truncated table, a repeated name, a misaligned address, an address that disagrees with its slave record or an ambiguous ARC level list.
- A voltage outside the board limits is refused. Enabling sends voltage, then mode, then enable. Boards must supply the limits and the regulator family for each rail.
- A bandwidth vote above the 14-bit field is refused. Average and peak of 1 keep the clocks of a QUP wrapper on.
- An ARC request selects the lowest sufficient level. It fails above the highest listed level instead of lowering the request.

The database layout, register offsets and mode numbers were checked against the public [SM8975 kernel source](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8975/tree/oneplus/sm8975_c_17.0_oneplus_16). The implementation is independent. The tests compare the kit with a separate Python model on synthetic databases. The AOP image of the Madrid release `OS4.0.37.0.XEOCNXM` holds three sets of ARC and BCM records. Placed behind a generated database header, all three were read correctly. They list `cx.lvl` at `0x30000`, `mx.lvl` at `0x30010` and `QUP4` at `0x50058`. The database that AOP builds at boot was not available.

## RPMh vote transport

`kits/Sm8975Platform/Rsc.c` sends one ordered request at a time through the three active command sets of the application RSC (DRV 2) and waits for every acknowledgement. The owner supplies register access, a pause and a poll limit, and serializes the calls. Nothing in this repository calls the kits yet and none is listed in `soc.toml`.

| Result | Meaning |
| --- | --- |
| `OK` | The completion bit is set and every command reports issued and completed. |
| `ARGUMENT`, `BUSY`, `FAULT` | The request was not sent. A set that refuses register writes is retired. |
| `UNKNOWN` | The request was sent without full acknowledgement. Any part may have taken effect or may still do so. |

- After `UNKNOWN` the set is left untouched and stays reserved. Further votes for the same resource return `BUSY`, including votes for another register of the same regulator. Other resources can use the remaining sets.
- A late acknowledgement releases the set and its resources at the next call. The earlier result stays unknown, so the caller must send the wanted state again.
- An active set that is busy without a request from this owner blocks all votes, because another agent is driving the controller.
- Opening accepts major versions 3 and 4 with at least eight command sets. It does not write any register. Sleep, wake and fast path sets are never touched.

The register layout and the 3 active, 2 sleep, 2 wake and 1 fast path split come from the public [SM8975 device tree](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8975) and kernel source. Upstream Linux documents that [version 4 keeps the version 3 offsets](https://github.com/torvalds/linux/commit/84684c57c9cd) and that [the trigger must be cleared after completion](https://github.com/torvalds/linux/commit/f87412d18edb). The base address, split and register offsets match the device tree and `qcom_rpmh` module of that Madrid release. The controller version is only known on a running device.

## QUP wrapper 4 clocks

`kits/Sm8975Platform/Qup.c` controls the clocks of the two serial engines at `0x1a80000` and `0x1a84000`. Send the `QUP4` bandwidth vote first because it feeds the core clocks.

- Turning an engine on sets five votes in GCC register `0x52018` and succeeds only when every clock reports running. Hardware gated bus clocks are accepted while their vote holds. A failure withdraws the votes of that call.
- The wrapper clocks stay on until neither engine uses them. Votes already set by the firmware and votes of other wrappers are never cleared.
- The root clock is not reprogrammed. The kit reads the eight levels prepared by the firmware and returns the selector for the fastest bus rate within the request. It fails if level control is off, and it skips a level with an unknown source.
- Both CX and MX feed the source clocks. The caller votes for both and passes the ceiling for the lower one: 60 MHz at level 56, 75 MHz at 64 and 120 MHz at 128.

This path needs no GDSC. The [SM8975 clock driver](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8975/blob/oneplus/sm8975_c_17.0_oneplus_16/drivers/clk/qcom/gcc-art.c) defines them only for PCIe, UFS and USB. The offsets for the first engine match the SM8850P values used by the [Iceland touch driver](https://github.com/UniXNU/UniXNU-iceland/blob/main/package/touch/IcelandTouchBoard.h). All offsets, vote bits, clock sources and ceilings match the `gcc-art` module of Madrid `OS4.0.37.0.XEOCNXM`. The eight prepared levels are only known on a running device.

## Pins

`kits/Sm8975Platform/Tlmm.c` selects pin functions, drives and reads levels and handles edge interrupts. Some pins belong to the secure world and touching them can stop the system. A board therefore lists the pins it has traced, and any other pin is refused without an access.

- An output level is latched and verified before the pin drives it. Pins shared with another processor are claimed first.
- The detector is changed only while the interrupt is masked, and an edge latched by the change is discarded. Level triggers are not supported.
- The kit configures the pin only. The owner handles the shared TLMM interrupt and any wake routing through the PDC.
- The register layout and the wrapper 4 pin functions match the `pinctrl-art` module of Madrid `OS4.0.37.0.XEOCNXM`.

## Kit tests

Run `python3 -m unittest discover -s tests -v` on Linux with Clang and LLVM on PATH. The host builds use ASan and UBSan. The register kits run against simulated hardware that rejects illegal accesses and sequences. The arm64e objects must have no undefined symbols. No vote has been sent to hardware.
