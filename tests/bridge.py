# SPDX-License-Identifier: BSD-2-Clause-Patent
# Copyright (c) 2027, JohnsonGee

"""Run a kit in a sanitized process and serve its register accesses from Python."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "kits/Sm8975Platform"
ONES = 0xffffffff


class Violation(Exception):
    """The kit broke a rule of the simulated hardware."""


class Bridge(unittest.TestCase):
    source = harness = None
    device = kit = None

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.exe = Path(folder.name) / "kit"
        subprocess.run(["clang", "-std=c11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-fno-omit-frame-pointer",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", f"-I{KIT}",
                        KIT / cls.source, ROOT / "tests" / cls.harness, "-o", cls.exe], check=True)

    def start(self, device):
        self.device = device
        self.kit = subprocess.Popen([self.exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop, self.kit)
        return device

    def stop(self, kit):
        _, errors = kit.communicate()
        self.assertEqual((kit.returncode, errors.decode()), (0, ""))

    def call(self, op, *values):
        """Returns the numbers of the result line."""
        self.kit.stdin.write((op + "".join(f" {v:x}" for v in values) + "\n").encode())
        self.kit.stdin.flush()
        while True:
            words = self.kit.stdout.readline().split()
            if not words:
                self.fail(self.kit.stderr.read().decode())
            numbers = [int(w, 16) for w in words[1:]]
            if words[0] == b"=":
                return numbers
            if words[0] == b"r":
                self.kit.stdin.write(b"%x\n" % self.device.read(*numbers))
                self.kit.stdin.flush()
            elif words[0] == b"w":
                self.device.write(*numbers)
            else:
                self.device.tick()
