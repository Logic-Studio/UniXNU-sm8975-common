"""Compile the shared description in isolation and with each supported revision."""
import argparse
from pathlib import Path
import struct
import subprocess
import tempfile
import tomllib

from ufs import audit, library, projection

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, nargs="+", default=[],
                        help="also compare UFS resources with local vendor_boot base DTBs")
    args = parser.parse_args()
    lib = library()
    refs = {path: projection(lib, path.read_bytes(), stock=True) for path in args.base}
    soc = tomllib.loads((ROOT / "soc.toml").read_text(encoding="utf-8"))
    if soc["schema_version"] != 2 or soc["soc"]["name"] != "sm8975":
        raise ValueError("wrong SoC identity")
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "check.dts"
        target = Path(tmp) / "check.dtb"
        for variant in ("common", "art-v1", "art-v2", "artp-v1", "artp-v2"):
            extra = '' if variant == 'common' else f'/include/ "{variant}.dtsi"\n'
            source.write_text('/dts-v1/;\n/include/ "sm8975.dtsi"\n' + extra +
                              '/ { compatible = "qcom,sm8975"; };\n', encoding='ascii')
            proc = subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-i", ROOT / "dts",
                                   "-o", target, source], stderr=subprocess.PIPE, check=False)
            if proc.returncode or proc.stderr:
                raise ValueError(proc.stderr.decode(errors="replace"))
            data = target.read_bytes()
            if struct.unpack_from(">II", data) != (0xd00dfeed, len(data)):
                raise ValueError("bad DTB")
            if (b"qcom,chipid\0" in data) != (variant != "common"):
                raise ValueError("unexpected GPU identity")
            count = audit(lib, data, refs)
            print(variant, len(data), "bytes,", count, "UFS fields,", len(refs), "local bases")


if __name__ == "__main__":
    main()
