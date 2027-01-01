# SPDX-License-Identifier: BSD-2-Clause-Patent
# Copyright (c) 2027, JohnsonGee

"""Run the QUP clock kit against a simulated clock controller."""
from fractions import Fraction
import random
import unittest

from bridge import ONES, Bridge, Violation

POLLS = 5
VOTES = 0x52018
OFF, GATED = 1 << 31, 1 << 1
BRANCHES = {22: 0x23548, 23: 0x2354c, 24: 0x23550, 25: 0x23564, 26: 0xa9004, 27: 0xa9140}
WRAPPER = 0xf << 22
ROOTS = (0xa9014, 0xa9150)
SOURCES = {0: 19200000, 1: 600000000, 6: 300000000}
TARGET = 15000000  # limit of both touch controllers


def level(source, divider=0, m=0, n=0):
    """Register values for source / divider * m / n. A divider of 2.5 is allowed."""
    config = source << 8 | (int(2*divider) - 1 if divider else 0) | (2 << 12 if n else 0) | 1 << 20
    return config, m, ~(n - m) & 0xffff if n else 0


# Rates that the vendor clock table lists for these root clocks.
TABLE = [level(6, 1, 384, 15625), level(6, 1, 768, 15625), level(0, 1), level(6, 1, 1536, 15625),
         level(6, 1, 8, 75), level(6, 1, 4, 25), level(6, 4), level(1, 5)]
RATES = [7372800, 14745600, 19200000, 29491200, 32000000, 48000000, 75000000, 120000000]


def rate(config, m, n):
    source = SOURCES.get(config >> 8 & 7)
    if source is None:
        return 0
    half = config & 31
    hz = int(source / Fraction(half + 1, 2)) if half else source
    if config >> 12 & 3:
        m &= 0xffff
        total = (~n & 0xffff) + m
        if not m or m == total:
            return 0
        hz = int(hz * Fraction(m, total))
    return hz


def choose(levels, target, ceiling, oversampling):
    best = None
    for index, words in enumerate(levels):
        hz = rate(*words)
        if not hz or hz > ceiling:
            continue
        # The serial engine only divides by whole numbers.
        divider = max(1, -(-hz // (oversampling*target)))
        serial = hz // (oversampling*divider)
        if divider <= 0xfff and serial and (best is None or (-serial, hz) < best[0]):
            best = (-serial, hz), [1, index, hz, serial]
    return best[1] if best else [0]


class Gcc:
    def __init__(self, votes=0):
        self.votes = votes
        self.latency = 1       # ticks from a vote until its clock runs
        self.broken = set()    # vote bits whose clock never starts
        self.gated = True      # bus clocks stop between accesses
        self.on = {bit: self.latency if votes >> bit & 1 else 0 for bit in BRANCHES}
        self.levels = [list(TABLE), list(TABLE)]
        self.control = [1, 1]
        self.writes = []
        self.stuck = self.dead = False

    def tick(self):
        for bit in BRANCHES:
            if self.votes >> bit & 1:
                self.on[bit] += 1

    def running(self, bit):
        return bit not in self.broken and self.votes >> bit & 1 and self.on[bit] >= self.latency

    def read(self, offset):
        if self.dead:
            return ONES
        if offset == VOTES:
            return self.votes
        for bit, branch in BRANCHES.items():
            if offset == branch:
                gated = GATED if self.gated and bit < 24 else 0
                return gated | (0 if self.running(bit) and not gated else OFF)
        for engine, root in enumerate(ROOTS):
            if offset == root + 0x14:
                return self.control[engine]
            for field, first in enumerate((0x1c, 0x5c, 0x9c)):
                index, rest = divmod(offset - root - first, 4)
                if index in range(8) and not rest:
                    return self.levels[engine][index][field]
        raise Violation(f"read of {offset:#x}")

    def write(self, offset, value):
        if offset != VOTES:
            raise Violation(f"write to {offset:#x}")
        self.writes.append(value)
        if self.dead or self.stuck:
            return
        if (value ^ self.votes) & ~(0x3f << 22):
            raise Violation("vote of another wrapper changed")
        for bit in BRANCHES:
            if not value >> bit & 1:
                self.on[bit] = 0
        self.votes = value


class Qup(Bridge):
    source, harness = "Qup.c", "qup.c"

    def attach(self, votes=0):
        device = self.start(Gcc(votes))
        self.assertEqual(self.call("o", POLLS), [1])
        self.assertEqual(device.writes, [])
        return device

    def on(self, engine):
        ok, = self.call("+", engine)
        if ok:
            for bit in (24, 25, 26 + engine):
                self.assertTrue(self.device.running(bit))
        return ok

    def off(self, engine):
        return self.call("-", engine)[0]

    def test_engines_share_the_wrapper(self):
        others = 0xf3c3_ffff & ~(0x3f << 22)
        for first, second in ((0, 1), (1, 0)):
            device = self.attach(others)
            self.assertEqual(self.on(first), 1)
            self.assertEqual(device.votes, others | WRAPPER | 1 << 26 + first)
            self.assertEqual(self.on(second), 1)
            self.assertEqual(self.off(first), 1)
            self.assertEqual(device.votes, others | WRAPPER | 1 << 26 + second)
            self.assertEqual(self.off(second), 1)
            self.assertEqual(device.votes, others)
        self.assertEqual((self.on(2), self.off(2), self.on(ONES)), (0, 0, 0))

    def test_firmware_votes_survive(self):
        for inherited in (WRAPPER, WRAPPER | 1 << 26, 1 << 22, 1 << 27):
            device = self.attach(inherited)
            for engine in (0, 1, 0):
                self.assertEqual(self.on(engine), 1)
                self.assertEqual(self.off(engine), 1)
                self.assertEqual(device.votes, inherited)

    def test_clock_that_does_not_start(self):
        for bit in BRANCHES:
            for gated in (False, True):
                device = self.attach(1 << 3)
                device.gated = gated
                device.broken = {bit}
                engine = int(bit == 27)
                # A gated bus clock cannot report a failure.
                expected = int(gated and bit < 24)
                self.assertEqual(self.on(engine), expected, bit)
                if not expected:
                    self.assertEqual(device.votes, 1 << 3)
                    device.broken = set()
                    self.assertEqual(self.on(engine), 1)

    def test_failure_keeps_the_other_engine(self):
        device = self.attach()
        self.assertEqual(self.on(0), 1)
        before = device.votes
        device.broken = {27}
        self.assertEqual(self.on(1), 0)
        self.assertEqual(device.votes, before)
        self.assertEqual(self.off(0), 1)
        self.assertEqual(device.votes, 0)

    def test_deadline(self):
        for latency, expected in ((POLLS, 1), (POLLS + 1, 0)):
            device = self.attach()
            device.gated = False
            device.latency = latency
            self.assertEqual(self.on(0), expected)

    def test_noc_state(self):
        device = self.attach()
        original = device.read
        for state, expected in ((2, 1), (0, 0), (1, 0), (3, 0), (6, 0)):
            device.read = lambda at, s=state: OFF | s << 28 if at == 0xa9004 else original(at)
            self.assertEqual(self.on(0), expected, state)

    def test_gating_only_excuses_the_bus_clocks(self):
        device = self.attach()
        original = device.read
        for bit in (24, 25, 26):
            device.read = lambda at, b=bit: OFF | GATED if at == BRANCHES[b] else original(at)
            self.assertEqual(self.on(0), 0, bit)

    def test_votes_of_others_after_release(self):
        device = self.attach()
        self.assertEqual((self.on(0), self.off(0)), (1, 1))
        # Somebody else needs the same clocks later.
        device.votes = WRAPPER | 1 << 26
        self.assertEqual((self.on(0), self.off(0)), (1, 1))
        self.assertEqual(device.votes, WRAPPER | 1 << 26)

    def test_open_forgets_old_votes(self):
        device = self.attach()
        self.assertEqual(self.on(0), 1)
        self.assertEqual(self.call("o", POLLS), [1])
        for engine in (1, 0):
            self.assertEqual((self.on(engine), self.off(engine)), (1, 1))
            self.assertEqual(device.votes, WRAPPER | 1 << 26)

    def test_dead_bus(self):
        device = self.attach()
        device.dead = True
        self.assertEqual((self.on(0), self.off(0)), (0, 0))
        self.assertEqual(self.call("f", 0, TARGET, 75000000, 1), [0])
        self.assertEqual(device.writes, [])
        device.dead = False
        # The bus dies after the votes were set.
        original = device.read
        for bit, branch in BRANCHES.items():
            device.read = lambda at, b=branch: ONES if at == b else original(at)
            self.assertEqual(self.on(int(bit == 27)), 0)
            self.assertEqual(device.votes, 0)

    def test_failure_that_cannot_be_undone(self):
        for engine in (0, 1):
            device = self.attach(1 << 3)
            original = device.read
            # The bus dies once the votes have reached the register.
            def dying(at):
                device.dead = device.dead or bool(device.writes)
                return ONES if device.dead else original(at)
            device.read = dying
            self.assertEqual((self.on(engine), self.off(engine)), (0, 0))
            self.assertEqual(device.votes, 1 << 3 | WRAPPER | 1 << 26 + engine)
            device.read, device.dead = original, False
            self.assertEqual(self.off(engine), 1)
            self.assertEqual(device.votes, 1 << 3)

    def test_votes_that_do_not_stick(self):
        device = self.attach()
        device.stuck = True
        self.assertEqual(self.on(0), 0)
        device.stuck = False
        self.assertEqual(self.on(0), 1)
        device.stuck = True
        self.assertEqual(self.off(0), 0)
        # The engine still counts as active, so the wrapper must stay on.
        device.stuck = False
        self.assertEqual((self.on(1), self.off(1)), (1, 1))
        self.assertEqual(device.votes, WRAPPER | 1 << 26)
        self.assertEqual(self.off(0), 1)
        self.assertEqual(device.votes, 0)

    def test_lost_votes_are_restored(self):
        device = self.attach()
        self.assertEqual(self.on(0), 1)
        device.votes = 0
        self.assertEqual(self.on(0), 1)
        self.assertEqual(device.votes, WRAPPER | 1 << 26)
        self.assertEqual(self.off(0), 1)
        self.assertEqual(device.votes, 0)

    def test_known_rates(self):
        self.assertEqual([rate(*words) for words in TABLE], RATES)
        device = self.attach()
        for ceiling, expected in ((75000000, [1, 6, 75000000, 15000000]), (60000000, [1, 1, 14745600, 14745600]),
                                  (120000000, [1, 6, 75000000, 15000000]), (7000000, [0])):
            for engine in (0, 1):
                self.assertEqual(self.call("f", engine, TARGET, ceiling, 1), expected)
        self.assertEqual(self.call("f", 0, TARGET, 60000000, 2), [1, 3, 29491200, 14745600])
        self.assertEqual(self.call("f", 0, 4000000, 75000000, 1), [1, 4, 32000000, 4000000])
        for bad in ((2, TARGET, 75000000, 1), (0, 0, 75000000, 1), (0, TARGET, 0, 1), (0, TARGET, 75000000, 0),
                    (0, TARGET, 75000000, 33), (0, 1, 75000000, 1)):
            self.assertEqual(self.call("f", *bad), [0])
        device.control = [0, 1]
        self.assertEqual(self.call("f", 0, TARGET, 75000000, 1), [0])
        self.assertEqual(self.call("f", 1, TARGET, 75000000, 1)[0], 1)
        self.assertEqual(device.writes, [])

    def test_random_rates(self):
        rng = random.Random(1201)
        device = self.attach()
        found = 0
        for _ in range(1500):
            engine = rng.randrange(2)
            device.levels[engine] = [
                rng.choice((rng.choice(TABLE), (rng.randrange(1 << 21), rng.randrange(1 << 17), rng.randrange(1 << 17)),
                            (rng.randrange(8) << 8 | rng.randrange(32) | 2 << 12, rng.randrange(4), 0xffff)))
                for _ in range(8)]
            request = (rng.choice((TARGET, 400000, 100000, 1, rng.randrange(1, 1 << 32))),
                       rng.choice((60000000, 75000000, 120000000, ONES)), rng.choice((1, 2, 32)))
            expected = choose(device.levels[engine], *request)
            found += expected[0]
            self.assertEqual(self.call("f", engine, *request), expected, (device.levels[engine], request))
        self.assertGreater(found, 500)

    def test_random_sequences(self):
        rng = random.Random(27)
        for _ in range(20):
            inherited = rng.getrandbits(32) & ~(1 << 31)
            device = self.attach(inherited)
            active, seen = set(), set()
            for _ in range(60):
                device.gated = bool(rng.randrange(2))
                device.latency = rng.choice((0, 1, POLLS, POLLS + 1))
                device.broken = {rng.choice(list(BRANCHES))} if not rng.randrange(5) else set()
                engine, before = rng.randrange(2), device.votes
                if rng.randrange(2):
                    ok = self.on(engine)
                    active |= {engine} if ok else set()
                    if not ok:
                        self.assertEqual(device.votes, before)
                else:
                    ok = self.off(engine)
                    self.assertEqual(ok, 1)
                    active.discard(engine)
                seen.add(ok)
                needed = (WRAPPER if active else 0) | sum(1 << 26 + e for e in active)
                self.assertEqual(device.votes, inherited | needed)
            self.assertIn(1, seen)


if __name__ == "__main__":
    unittest.main()
