"""Compare inert SM8975 UFS resources with locally supplied stock base DTBs."""
import ctypes as ct
from ctypes.util import find_library
import hashlib
import os
import struct


GIC = "/soc/interrupt-controller@17000000"
RSC = "/soc/rsc@18900000"
PATHS = {
    "gic": GIC, "its": GIC + "/msi-controller@17040000",
    "host": "/soc/ufshc@1d84000", "phy": "/soc/phy@1d80000",
    "smmu": "/soc/iommu@2e00000", "gcc": "/soc/clock-controller@100000",
    "tcsr": "/soc/clock-controller@3b13040", "rsc": RSC, "drv": RSC + "/drv-2",
    "rpmh": RSC + "/drv-2/clock-controller",
    **{p: "/clock-ufs-" + p for p in ("rx0", "rx1", "tx0")},
}
STOCK = dict(PATHS, smmu="/soc/apps-smmu@2e00000", phy="/soc/ufsphy_mem@1d80000",
             drv=RSC + "/drv@2", rpmh=RSC + "/drv@2/clock-controller",
             **{p: f"/soc/clocks/ufs_phy_{p[:2]}_symbol_{p[2]}_clk"
                for p in ("rx0", "rx1", "tx0")})
FIELDS = {
    "gic": "compatible reg interrupt-controller #interrupt-cells #address-cells #size-cells",
    "its": "compatible reg msi-controller #msi-cells",
    "host": ("compatible reg reg-names interrupts #reset-cells dma-coherent phy-names "
             "lanes-per-direction clock-names status"),
    "phy": "reg reg-names #phy-cells lanes-per-direction clock-names status",
    "smmu": "compatible reg #iommu-cells dma-coherent",
    "gcc": "compatible reg #clock-cells #reset-cells #power-domain-cells",
    "tcsr": "compatible reg #clock-cells #reset-cells",
    "rsc": "compatible reg reg-names", "drv": "qcom,drv-id",
    "rpmh": "compatible #clock-cells",
    **{p: "compatible #clock-cells clock-frequency clock-output-names"
       for p in ("rx0", "rx1", "tx0")},
}
LINKS = {
    "clocks": "#clock-cells", "iommus": "#iommu-cells", "phys": "#phy-cells",
    "power-domains": "#power-domain-cells", "msi-parent": "#msi-cells", "resets": "#reset-cells",
}
# SHA-256 over the sorted, provider-normalized fields of each of eight stock bases.
EXPECTED = "a2fcb4faa8d8ad27c12280d8cc7bec67383fd54e0095575fb02932edea8f4318"


def library():
    name = find_library("fdt") if os.name != "nt" else find_library("libfdt-1.dll")
    if not name:
        raise RuntimeError("libfdt from device-tree-compiler required")
    lib = ct.CDLL(name)
    lib.fdt_check_full.argtypes = [ct.c_void_p, ct.c_size_t]
    lib.fdt_path_offset.argtypes = [ct.c_void_p, ct.c_char_p]
    lib.fdt_node_offset_by_phandle.argtypes = [ct.c_void_p, ct.c_uint32]
    lib.fdt_getprop.argtypes = [ct.c_void_p, ct.c_int, ct.c_char_p, ct.POINTER(ct.c_int)]
    lib.fdt_getprop.restype = ct.c_void_p
    return lib


def projection(lib, data, *, stock=False):
    if (len(data) < 40 or lib.fdt_check_full(data, len(data))
            or struct.unpack_from(">I", data, 4)[0] != len(data)):
        raise ValueError("invalid DTB")
    paths = STOCK if stock else PATHS
    offsets = {p: lib.fdt_path_offset(data, n.encode()) for p, n in paths.items()}
    if min(offsets.values()) < 0:
        raise ValueError("missing resource " + str([p for p, n in offsets.items() if n < 0]))
    roles = {v: k for k, v in offsets.items()}

    def prop(p, k, optional=False):
        length = ct.c_int()
        node = offsets[p] if p in offsets else lib.fdt_path_offset(data, p.encode())
        ref = lib.fdt_getprop(data, node, k.encode(), ct.byref(length))
        if not ref:
            if optional and length.value == -1:  # FDT_ERR_NOTFOUND
                return None
            raise ValueError(f"missing {p}/{k}")
        return ct.string_at(ref, length.value)

    def provider(handle):
        off = lib.fdt_node_offset_by_phandle(data, handle)
        if off not in roles:
            raise ValueError(f"unknown UFS provider {handle}")
        return roles[off]

    fields = {f"{p}/{k}": prop(p, k).hex() for p, keys in FIELDS.items() for k in keys.split()}
    # Use the nearest interrupt-parent, allowing the redundant stock SoC property.
    parent = next(prop(p, "interrupt-parent") for p in ("host", "/soc", "/")
                  if prop(p, "interrupt-parent", True) is not None)
    if provider(struct.unpack(">I", parent)[0]) != "gic":
        raise ValueError("UFS interrupt parent")
    # The original empty ranges is identity. Our narrower mapping covers the ITS exactly.
    if prop("gic", "ranges") != (b"" if stock else struct.pack(">4I", 0x17040000, 0, 0x17040000, 0x20000)):
        raise ValueError("ITS address translation")
    for p, names in (("host", "phys iommus msi-parent clocks power-domains"),
                     ("phy", "resets clocks power-domains")):
        for k in names.split():
            cells = [v for v, in struct.iter_unpack(">I", prop(p, k))]
            specs = []
            while cells:
                src = provider(cells.pop(0))
                n, = struct.unpack(">I", prop(src, LINKS[k]))
                if n > len(cells):
                    raise ValueError(f"short {p}/{k}")
                specs.append(src + ":" + ",".join(map(str, cells[:n])))
                del cells[:n]
            fields[f"{p}/{k}"] = " ".join(specs)
    if not stock:
        for p in paths.keys() - {"gic"}:
            if prop(p, "status") != b"disabled\0" or prop(p, "unixnu,adt-name", True) is not None:
                raise ValueError(f"unexpected active peripheral {p}")
        for p, k in (("phy", "compatible"), ("host", "reset-gpios"), ("host", "resets"),
                     ("host", "memory-region")):
            if prop(p, k, True) is not None:
                raise ValueError(f"unexpected board policy {p}/{k}")
    return fields


def audit(lib, data, references):
    fields = projection(lib, data)
    for path, stock in references.items():
        diff = [k for k, v in fields.items() if stock.get(k) != v]
        if diff:
            raise ValueError(f"{path} differs at {diff}")
    digest = hashlib.sha256("".join(f"{k}={v}\n" for k, v in sorted(fields.items())).encode()).hexdigest()
    if digest != EXPECTED:
        raise ValueError(f"unexpected UFS resource digest {digest}")
    return len(fields)
