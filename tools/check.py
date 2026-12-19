"""Compile the shared description in isolation and with each supported revision."""
from pathlib import Path
import struct
import subprocess
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def main():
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
            print(variant, len(data), "bytes")


if __name__ == "__main__":
    main()
