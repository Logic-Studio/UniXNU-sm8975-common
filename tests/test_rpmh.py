# SPDX-License-Identifier: BSD-2-Clause-Patent
# Copyright (c) 2027, JohnsonGee

"""Compare the RPMh kit with an independent model on synthetic command databases."""
from pathlib import Path
import random
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "kits/Sm8975Platform"
OK, ARGUMENT, ABSENT, CORRUPT, MISSING, DUPLICATE = range(6)
ARC, VRM, BCM = 3, 4, 5
PLAIN, LDO5, LDO7, HFSMPS, FTSMPS, BOB = range(6)
PASS, RET, LPM, AUTO, HPM, NONE = range(6)
MODES = {
    LDO5: {PASS: 2, RET: 3, LPM: 4, HPM: 7},
    LDO7: {RET: 3, LPM: 4, AUTO: 5, HPM: 7},
    HFSMPS: {RET: 3, LPM: 4, AUTO: 6, HPM: 7},
    FTSMPS: {RET: 3, HPM: 7},
    BOB: {PASS: 2, LPM: 4, AUTO: 6, HPM: 7},
}


def database(slaves, tail=b""):
    """slaves: [(kind, [(name, address, aux bytes)])]"""
    area, records = bytearray(), b""
    for kind, entries in slaves:
        heads = len(area)
        data = heads + 24 * len(entries)
        aux, rows = bytearray(), b""
        for name, address, value in entries:
            rows += struct.pack("<8s3I2H", name.encode(), 0, 0, address, len(value), len(aux))
            aux += value
        area += rows + aux
        records += struct.pack("<4H4H", kind, heads, data, len(entries), 0x0100, 0, 0, 0)
    return struct.pack("<2I", 1, 0x0c0330db) + records.ljust(128, b"\0") + bytes(8) + bytes(area) + tail


def levels(*values, pad=0):
    return struct.pack(f"<{len(values)}H", *values) + bytes(pad)


def find(db, name):
    """Independent reading of the layout. Returns the harness output line."""
    raw = name.encode("latin1")
    if not raw or len(raw) > 8:
        return str(ARGUMENT)
    if len(db) < 144 or db[4:8] != bytes.fromhex("db30030c"):
        return str(ABSENT)
    hits = []
    for kind, heads, data, count in (struct.unpack_from("<4H", db, 8 + 16*i) for i in range(8)):
        if not kind:
            break
        table = db[144+heads:144+heads+24*count]
        if 144 + heads > len(db) or len(table) != 24 * count:
            return str(CORRUPT)
        for row in struct.iter_unpack("<8s3I2H", table):
            if row[0] == raw.ljust(8, b"\0"):
                hits.append((kind, row[3], 144 + data + row[5], row[4]))
        if len(hits) > 1:
            return str(DUPLICATE)
    if not hits:
        return str(MISSING)
    (kind, address, at, length), = hits
    step = 16 if kind == VRM else 4
    if kind not in (ARC, VRM, BCM) or not address or address % step or address >> 16 & 7 != kind:
        return str(CORRUPT)
    if length and at + length > len(db):
        return str(CORRUPT)
    listed = []
    if kind == ARC:
        if not length or length % 2 or length > 64:
            return str(CORRUPT)
        listed = [v for v, in struct.iter_unpack("<H", db[at:at+length])]
        while len(listed) > 1 and not listed[-1]:
            listed.pop()
        if any(b <= a for a, b in zip(listed, listed[1:])):
            return str(CORRUPT)
    return " ".join([str(OK), f"{address:x}", str(kind), str(len(listed)), *map(str, listed)])


def vrm_on(address, kind, low, high, regulator, uv, mode):
    allowed = {NONE: None} if regulator == PLAIN else MODES.get(regulator, {})
    if (kind != VRM or not address or address % 16 or address >> 16 & 7 != VRM or not 0 < low <= uv <= high or
            uv % 1000 or uv > 8191000 or mode not in allowed):
        return "0"
    votes = [(address, uv // 1000)]
    if allowed[mode]:
        votes.append((address + 8, allowed[mode]))
    votes.append((address + 4, 1))
    return " ".join([str(len(votes)), *(f"{a:x}:{v:x}" for a, v in votes)])


def arc_vote(address, kind, listed, low, high, level):
    if kind != ARC or not address or address % 4 or address >> 16 & 7 != ARC or not 0 < len(listed) <= 32:
        return "0"
    if level == 0:
        return "0" if listed[0] else f"1 {address:x}:0"
    reachable = [i for i, v in enumerate(listed) if v >= level]
    if not low <= level <= high or not reachable or listed[reachable[0]] > high:
        return "0"
    return f"1 {address:x}:{reachable[0]:x}"


def bcm_vote(address, kind, average, peak):
    if kind != BCM or not address or address % 4 or address >> 16 & 7 != BCM or max(average, peak) > 16383:
        return "0"
    return f"1 {address:x}:{(1 << 30) + (bool(average or peak) << 29) + (average << 14) + peak:x}"


def lookup(db, name):
    raw = name.encode("latin1")
    return b"f" + struct.pack("<2I", len(db), len(raw)) + db + raw


def resource(op, address, kind, listed, *extra):
    return op + struct.pack(f"<{35+len(extra)}I", address, kind, len(listed) & 255,
                            *(list(listed[:32]) + [0] * 32)[:32], *extra)


class Rpmh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.out = Path(folder.name)
        cls.exe = cls.out / "rpmh"
        subprocess.run(["clang", "-std=c11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-fno-omit-frame-pointer",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", f"-I{KIT}",
                        KIT / "Rpmh.c", ROOT / "tests/rpmh.c", "-o", cls.exe], check=True)

    def replay(self, cases):
        """cases: [(input bytes, expected line)]"""
        proc = subprocess.run([self.exe], input=b"".join(c for c, _ in cases), capture_output=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace")[-2000:])
        lines = proc.stdout.decode().splitlines()
        self.assertEqual(len(lines), len(cases))
        for i, (line, (_, expected)) in enumerate(zip(lines, cases)):
            self.assertEqual(line, expected, f"case {i}")
        return lines

    def expect(self, db, name, line):
        self.assertEqual(find(db, name), line, "model")
        self.replay([(lookup(db, name), line)])

    def test_lookup(self):
        full = tuple(range(0, 320, 10))
        db = database([(ARC, [("cx.lvl", 0x30010, levels(0, 16, 48, 64, pad=24)), ("full.lvl", 0x30020, levels(*full))]),
                       (VRM, [("L10B_E0", 0x40a00, b""), ("vrm.wcal", 0x40b00, b"\1")]),
                       (BCM, [("SH0", 0x50004, bytes(8))])])
        self.expect(db, "cx.lvl", "0 30010 3 4 0 16 48 64")
        self.expect(db, "full.lvl", "0 30020 3 32 " + " ".join(map(str, full)))
        self.expect(db, "L10B_E0", "0 40a00 4 0")
        self.expect(db, "vrm.wcal", "0 40b00 4 0")
        self.expect(db, "SH0", "0 50004 5 0")
        for name in ("L10B_E", "L10B_E00", "l10b_e0", "x"):
            self.expect(db, name, str(MISSING))
        for name in ("", "vrm.wcal1", "a" * 40):
            self.expect(db, name, str(ARGUMENT))

    def test_rejected_databases(self):
        good = database([(ARC, [("cx.lvl", 0x30010, levels(0, 16))])])
        self.expect(good, "cx.lvl", "0 30010 3 2 0 16")
        self.expect(good[:143], "cx.lvl", str(ABSENT))
        self.expect(good[:4] + b"\0" + good[5:], "cx.lvl", str(ABSENT))
        for size in range(144, len(good)):
            self.expect(good[:size], "cx.lvl", str(CORRUPT))
        entry = ("cx.lvl", 0x30010, levels(0, 16))
        self.expect(database([(ARC, [entry, entry])]), "cx.lvl", str(DUPLICATE))
        self.expect(database([(ARC, [entry]), (VRM, [("cx.lvl", 0x40010, b"")])]), "cx.lvl", str(DUPLICATE))
        # Unordered, repeated, interrupted, odd, empty or oversized level lists.
        for aux in (levels(0, 48, 16), levels(0, 16, 16), levels(0, 16, 0, 48), levels(0, 16) + b"\1", b"",
                    levels(*range(33))):
            self.expect(database([(ARC, [("cx.lvl", 0x30010, aux)])]), "cx.lvl", str(CORRUPT))
        # Null, unaligned or mismatched addresses and an unknown slave.
        for kind, address in ((ARC, 0), (ARC, 0x30012), (ARC, 0x40010), (VRM, 0x40004), (VRM, 0x50000), (6, 0x60000)):
            self.expect(database([(kind, [("x", address, levels(0, 16))])]), "x", str(CORRUPT))

    def test_damaged_databases(self):
        rng = random.Random(8975)
        names = ["cx.lvl", "mx.lvl", "L10B_E0", "S4C_E0", "SH0", "none"]
        base = database([(ARC, [("cx.lvl", 0x30010, levels(0, 16, 48, 64, 128, pad=6)),
                                ("mx.lvl", 0x30000, levels(16, 48))]),
                         (VRM, [("L10B_E0", 0x40a00, b""), ("S4C_E0", 0x40b10, b"\1\2")]),
                         (BCM, [("SH0", 0x50004, bytes(8))])], tail=bytes(40))
        cases = []
        for _ in range(20000):
            db = bytearray(base)
            for _ in range(rng.randrange(1, 5)):
                db[rng.choice((rng.randrange(len(db)), rng.randrange(8, 56), rng.randrange(144, len(db))))] = \
                    rng.choice((0, 1, 255, rng.randrange(256)))
            if not rng.randrange(4):
                del db[rng.randrange(len(db)):]
            name = rng.choice(names)
            cases.append((lookup(bytes(db), name), find(bytes(db), name)))
        seen = {line.split()[0] for line in self.replay(cases)}
        # Overlapping tables can also list one entry twice.
        self.assertLessEqual({str(x) for x in (OK, ABSENT, CORRUPT, MISSING, DUPLICATE)}, seen)

    def test_vrm(self):
        def case(address, kind, *vote):
            return resource(b"v", address, kind, [], *vote), vrm_on(address, kind, *vote)

        # The touch IO rail, then a plain camera rail without a mode register.
        self.replay([
            (resource(b"v", 0x40a00, VRM, [], 1800000, 1800000, LDO7, 1800000, AUTO), "3 40a00:708 40a08:5 40a04:1"),
            (resource(b"v", 0x40a00, VRM, [], 1800000, 3300000, PLAIN, 2800000, NONE), "2 40a00:af0 40a04:1"),
            (resource(b"o", 0x40a00, VRM, []), "1 40a04:0"),
            (resource(b"o", 0x30a00, ARC, []), "0"),
            (resource(b"o", 0x40a04, VRM, []), "0"),
        ])
        cases = [case(0x40a00, VRM, low, high, regulator, uv, mode)
                 for low, high in ((1800000, 1800000), (1200000, 1256000), (0, 1800000), (1800000, 1200000),
                                   (8000000, 9000000), (1199500, 1200500))
                 for regulator in (*range(7), 0xffffffff)
                 for uv in (0, 999, 1000, 1199000, 1200000, 1200001, 1200500, 1256000, 1257000, 1800000, 1801000,
                            8191000, 8192000, 0xffffffff)
                 for mode in (*range(7), 0xffffffff)]
        cases += [case(address, kind, 1800000, 1800000, LDO7, 1800000, AUTO)
                  for address in (0, 0x40a00, 0x40a04, 0x30a00, 0x50a00) for kind in range(8)]
        accepted = sum(line != "0" for line in self.replay(cases))
        self.assertGreater(accepted, 50)

    def test_arc(self):
        off, on = [0, 16, 48, 64, 128], [16, 48, 64]
        self.replay([
            (resource(b"a", 0x30010, ARC, off, 16, 65535, 48), "1 30010:2"),
            (resource(b"a", 0x30010, ARC, off, 16, 65535, 49), "1 30010:3"),
            (resource(b"a", 0x30010, ARC, off, 16, 65535, 129), "0"),
            (resource(b"a", 0x30010, ARC, off, 16, 63, 49), "0"),
            (resource(b"a", 0x30010, ARC, off, 48, 65535, 16), "0"),
            (resource(b"a", 0x30010, ARC, off, 48, 65535, 0), "1 30010:0"),
            (resource(b"a", 0x30010, ARC, on, 16, 65535, 0), "0"),
        ])
        full = list(range(0, 320, 10))
        cases = []
        for listed in (off, on, full, [], full + [330], [0], [65535]):
            for low, high in ((0, 65535), (16, 65535), (48, 64), (64, 48), (0, 0)):
                for level in (0, 1, 15, 16, 17, 47, 48, 49, 64, 65, 128, 129, 310, 311, 65535, 65536, 0xffffffff):
                    for address, kind in ((0x30010, ARC), (0x40010, VRM), (0x30010, VRM), (0, ARC)):
                        cases.append((resource(b"a", address, kind, listed, low, high, level),
                                      arc_vote(address, kind, listed, low, high, level)))
        self.assertGreater(sum(line != "0" for line in self.replay(cases)), 50)

    def test_bcm(self):
        # The minimum vote that keeps the core clocks of a QUP wrapper on.
        self.replay([(resource(b"b", 0x50010, BCM, [], 1, 1), "1 50010:60004001"),
                     (resource(b"b", 0x50010, BCM, [], 0, 0), "1 50010:40000000")])
        values = (0, 1, 2, 0x1fff, 0x3fff, 0x4000, 0xffffffff)
        cases = [(resource(b"b", address, kind, [], x, y), bcm_vote(address, kind, x, y))
                 for address in (0, 0x50010, 0x50012, 0x40010, 0x60010) for kind in range(8)
                 for x in values for y in values]
        self.assertEqual(sum(line != "0" for line in self.replay(cases)), 25)

    def test_kernel_object(self):
        sources = sorted(KIT.glob("*.c"))
        self.assertGreater(len(sources), 1)
        for source in sources:
            target = self.out / f"{source.stem}.o"
            subprocess.run(["clang", "-target", "arm64e-apple-ios27.0", "-Oz", "-mkernel", "-ffreestanding",
                            "-mgeneral-regs-only", "-fno-common", "-Wall", "-Wextra", "-Werror", "-c", source,
                            "-o", target], check=True)
            undefined = subprocess.run(["llvm-nm", "-u", target], capture_output=True, text=True, check=True)
            self.assertEqual(undefined.stdout.strip(), "", source.name)


if __name__ == "__main__":
    unittest.main()
