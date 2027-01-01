# SPDX-License-Identifier: BSD-2-Clause-Patent
# Copyright (c) 2027, JohnsonGee

"""Run the pin kit against a simulated pin controller."""
import random
import unittest

from bridge import ONES, Bridge, Violation

POLLS = 4
# The main touch pins of a board: SPI, reset, interrupt, supply and sync.
SPI, RESET, IRQ, SUPPLY, SYNC = (48, 49, 50, 51), 66, 158, 159, 223
PINS = (*SPI, RESET, IRQ, SUPPLY, SYNC)
NONE, DOWN, UP = 0, 1, 3
INPUT, LOW, HIGH = range(3)
FUNCTION, OUTPUT, SHARED, OWNED = 15 << 2, 1 << 9, 1 << 11, 1 << 12
ENABLE, DETECT, TARGET_US = 1, 1 << 4, 3 << 8


class Pin:
    def __init__(self, control=0x0c1, external=1):
        self.control, self.level, self.interrupt, self.status = control, 0, 0x0e2, 0
        self.external = external
        self.pads = [self.pad()]

    def driven(self):
        return self.control & OUTPUT and not self.control & FUNCTION and (not self.control & SHARED or
                                                                          self.control & OWNED)

    def pad(self):
        return self.level >> 1 & 1 if self.driven() else self.external

    def settle(self):
        """Record the pad and latch a configured edge."""
        now, before = self.pad(), self.pads[-1]
        if now == before:
            return
        self.pads.append(now)
        kind = self.interrupt >> 2 & 3
        if self.interrupt & DETECT and (kind == 1 and now or kind == 2 and not now or kind == 3):
            self.status = 1

    def outside(self, level):
        self.external = level
        self.settle()


class Tlmm:
    def __init__(self):
        self.pins = {pin: Pin(0x0c1 | (SHARED if pin in SPI else 0) | 1 << 15) for pin in PINS}
        self.writes = 0
        self.stuck = None
        self.dead = False
        self.delivered = []

    def tick(self):
        pass

    def locate(self, offset):
        pin, field = divmod(offset - 0x100000, 0x1000)
        if pin not in self.pins or field not in (0, 4, 8, 12):
            raise Violation(f"access to {offset:#x}")
        return self.pins[pin], field

    def read(self, offset):
        pin, field = self.locate(offset)
        if self.dead:
            return ONES
        return {0: pin.control, 4: pin.level & ~1 | pin.pad(), 8: pin.interrupt, 12: pin.status}[field]

    def write(self, offset, value):
        pin, field = self.locate(offset)
        self.writes += 1
        if self.dead or field == self.stuck:
            return
        if field == 0:
            if (value ^ pin.control) & ~0x13ff:
                raise Violation("unknown control bits changed")
            pin.control = value
        elif field == 4:
            pin.level = value & 2
        elif field == 8:
            if (value ^ pin.interrupt) & ~0x71f:
                raise Violation("unknown interrupt bits changed")
            if (value ^ pin.interrupt) & (DETECT | 0xe):
                if value & ENABLE:
                    raise Violation("detector changed while the interrupt is enabled")
                pin.status = 1  # the hardware may latch a false edge here
            pin.interrupt = value
            if value & ENABLE and pin.status and value & 0x700 == TARGET_US:
                self.delivered.append(offset)
        else:
            if value:
                raise Violation("interrupt status is cleared by writing zero")
            pin.status = 0
        pin.settle()


class TlmmTest(Bridge):
    source, harness = "Tlmm.c", "tlmm.c"

    def attach(self):
        device = self.start(Tlmm())
        self.assertEqual(self.call("o", POLLS, len(PINS), *PINS), [1, 0])
        self.assertEqual(device.writes, 0)
        return device

    def set(self, pin, function=0, milliamps=2, pull=NONE, drive=INPUT):
        return self.call("s", pin, function, milliamps, pull, drive)[0]

    def test_spi_pins(self):
        device = self.attach()
        for pin in SPI:
            self.assertEqual(self.set(pin, 1, 6), 1)
            # Function 1 at 6 mA, claimed from the other processor.
            self.assertEqual(device.pins[pin].control, 1 << 15 | SHARED | OWNED | 2 << 6 | 1 << 2)
        self.assertEqual(self.set(IRQ, 0, 8, UP), 1)
        self.assertEqual(device.pins[IRQ].control, 1 << 15 | 3 << 6 | 3)

    def test_all_settings(self):
        device = self.attach()
        for function in range(17):
            for milliamps in range(19):
                for pull in range(5):
                    for drive in range(4):
                        valid = (function <= 10 and milliamps in range(2, 17, 2) and pull in (NONE, DOWN, UP) and
                                 drive <= HIGH and (not function or drive == INPUT))
                        before = device.pins[SYNC].control
                        self.assertEqual(self.set(SYNC, function, milliamps, pull, drive), int(valid))
                        after = device.pins[SYNC].control
                        expected = (1 << 15 | pull | function << 2 | (milliamps // 2 - 1) << 6 |
                                    (OUTPUT if drive else 0)) if valid else before
                        self.assertEqual(after, expected)

    def test_reset_line_has_no_glitch(self):
        for external in (0, 1):
            for old in (0, 2):
                for drive in (LOW, HIGH):
                    device = self.attach()
                    pin = device.pins[RESET]
                    pin.external, pin.level, pin.pads = external, old, [external]
                    self.assertEqual(self.set(RESET, 0, 2, NONE, drive), 1)
                    level = int(drive == HIGH)
                    self.assertEqual(pin.pads, [external] if external == level else [external, level])

    def test_reset_pulse(self):
        device = self.attach()
        pin = device.pins[RESET]
        self.assertEqual(self.call("w", RESET, 1), [0, 0])
        self.assertEqual(device.writes, 0)
        self.assertEqual(self.set(RESET, 0, 2, NONE, LOW), 1)
        for level in (1, 1, 0, 1):
            self.assertEqual(self.call("w", RESET, level), [1, 0])
            self.assertEqual(self.call("r", RESET), [1, level])
        self.assertEqual(pin.pads, [1, 0, 1, 0, 1])
        # A peripheral function ignores the latch, so a write is refused.
        for leftover in (0, OUTPUT):
            self.assertEqual(self.set(RESET, 1), 1)
            pin.control |= leftover
            self.assertEqual(self.call("w", RESET, 0), [0, 0])

    def test_shorted_output(self):
        """The latch is checked, the pad is reported separately."""
        device = self.attach()
        pin = device.pins[SUPPLY]
        pin.pad = lambda: 0
        self.assertEqual(self.set(SUPPLY, 0, 2, NONE, HIGH), 1)
        self.assertEqual(self.call("r", SUPPLY), [1, 0])

    def test_edges(self):
        for falling in (0, 1):
            device = self.attach()
            pin = device.pins[IRQ]
            active, idle = 1 - falling, falling
            self.assertEqual(self.set(IRQ, 0, 2, UP), 1)
            pin.outside(idle)
            self.assertEqual(self.call("a", IRQ, falling), [1, 0])
            self.assertEqual(pin.interrupt, 0x0e0 & ~0xc | 2 | DETECT | ENABLE | TARGET_US | (8 if falling else 4))
            # The false edge of the detector was never delivered.
            self.assertEqual(device.delivered, [])
            self.assertEqual(self.call("p", IRQ), [1, 0])
            pin.outside(active)
            self.assertEqual(self.call("p", IRQ), [1, 1])
            self.assertEqual(self.call("c", IRQ), [1, 0])
            pin.outside(idle)
            self.assertEqual(self.call("p", IRQ), [1, 0])
            # An edge during the service is kept.
            pin.outside(active)
            self.assertEqual(self.call("p", IRQ), [1, 1])
            self.assertEqual(self.call("d", IRQ), [1, 0])
            self.assertEqual(pin.interrupt & (ENABLE | DETECT), DETECT)
            # Arming again changes the edge without a delivery, also when the
            # interrupt is still enabled.
            for edge in (active, idle):
                self.assertEqual(self.call("a", IRQ, edge), [1, 0])
                self.assertEqual((device.delivered, pin.status), ([], 0))

    def test_only_inputs_can_be_armed(self):
        device = self.attach()
        self.assertEqual(self.set(IRQ, 0, 2, NONE, LOW), 1)
        writes = device.writes
        self.assertEqual(self.call("a", IRQ, 1), [0, 0])
        self.assertEqual(self.call("a", SPI[0], 1), [1, 0])
        self.assertEqual(self.set(SPI[0], 1), 1)
        self.assertEqual(self.call("a", SPI[0], 1), [0, 0])
        self.assertEqual(device.pins[IRQ].interrupt, 0x0e2)
        self.assertGreater(device.writes, writes)

    def test_refused_writes(self):
        for field, calls in ((0, [("s", RESET, 0, 2, 0, HIGH), ("s", SPI[0], 1, 6, 0, INPUT)]),
                             (4, [("s", RESET, 0, 2, 0, HIGH)]), (8, [("a", IRQ, 1)])):
            for request in calls:
                device = self.attach()
                device.stuck = field
                self.assertEqual(self.call(*request), [0, 0])
                # A level that did not latch must never reach the pad.
                self.assertEqual(device.pins[RESET].pads, [1])
                self.assertEqual(device.delivered, [])
        device = self.attach()
        self.assertEqual(self.set(RESET, 0, 2, NONE, LOW), 1)
        device.stuck = 4
        self.assertEqual(self.call("w", RESET, 1), [0, 0])
        device = self.attach()
        self.assertEqual(self.call("a", IRQ, 1), [1, 0])
        device.stuck = 8
        self.assertEqual(self.call("d", IRQ), [0, 0])

    def test_dead_bus(self):
        device = self.attach()
        device.dead = True
        for request in (("s", RESET, 0, 2, 0, HIGH), ("w", RESET, 1), ("r", RESET), ("a", IRQ, 1), ("d", IRQ),
                        ("p", IRQ), ("c", IRQ)):
            self.assertEqual(self.call(*request), [0, 0])
        self.assertEqual(device.writes, 0)

    def test_bus_lost_during_a_write(self):
        """All ones read back must not pass for a high level."""
        device = self.attach()
        self.assertEqual(self.set(RESET, 0, 2, NONE, LOW), 1)
        original = device.write

        def dying(offset, value):
            device.dead = True
            original(offset, value)
        device.write = dying
        self.assertEqual(self.call("w", RESET, 1), [0, 0])
        self.assertEqual(device.pins[RESET].pads[-1], 0)

    def test_random_sequences(self):
        rng = random.Random(226)
        device = self.attach()
        model = {pin: None for pin in PINS}
        for _ in range(4000):
            pin = rng.choice(PINS)
            action = rng.randrange(4)
            if action == 0:
                function = rng.choice((0, 0, 1, 10))
                setting = (function, rng.randrange(2, 17, 2), rng.choice((NONE, DOWN, UP)),
                           INPUT if function else rng.randrange(3))
                self.assertEqual(self.set(pin, *setting), 1)
                model[pin] = setting[0], setting[3]
            elif action == 1:
                output = model[pin] is not None and model[pin][0] == 0 and model[pin][1] != INPUT
                level = rng.randrange(2)
                self.assertEqual(self.call("w", pin, level)[0], int(output))
                if output:
                    model[pin] = 0, HIGH if level else LOW
            elif action == 2:
                device.pins[pin].outside(rng.randrange(2))
            state = model[pin]
            expected = device.pins[pin].external
            if state is not None and state[1] != INPUT:
                expected = int(state[1] == HIGH)
            self.assertEqual(self.call("r", pin), [1, expected])


if __name__ == "__main__":
    unittest.main()
