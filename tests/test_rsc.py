# SPDX-License-Identifier: BSD-2-Clause-Patent
# Copyright (c) 2027, JohnsonGee

"""Run the RSC kit against a simulated controller that rejects illegal register sequences."""
import random
import unittest

from bridge import ONES, Bridge, Violation

OK, ARGUMENT, UNSUPPORTED, BUSY, FAULT, UNKNOWN = range(6)
POLLS = 6
ACTIVE, TRIGGER = 1 << 16, 1 << 24
DONE = 1 << 16 | 1 << 8
# The main touch IO rail at 1.8 V in automatic mode, from the vote encoder.
L10B_ON = [(0x40a00, 1800), (0x40a08, 5), (0x40a04, 1)]
L10B_OFF = [(0x40a04, 0)]
L5M_ON = [(0x40500, 3300), (0x40504, 1)]
CX = [(0x30010, 3)]


def same(a, b):
    return a == b or a >> 16 & 7 == 4 and a >> 4 & 0xffff == b >> 4 & 0xffff


class Set:
    def __init__(self):
        self.control = self.wait = self.enable = 0
        self.commands = [[0, 0, 0, 0] for _ in range(16)]  # message, address, data, result
        self.running = []   # indexes still to acknowledge
        self.busy = False
        self.settle = 0     # ticks until idle after the last acknowledgement
        self.delay = self.wait_ticks = 0
        self.skip = set()


class Device:
    """DRV 2 with eight command sets. Time advances by one tick per pause."""

    def __init__(self, version=4, sets=8, depth=16):
        self.id = version << 16 | 0x0500
        self.config = depth << 27 | sets << 12 | 0x3f << 6 | 0x3f
        self.sets = [Set() for _ in range(8)]
        self.irq_enable = 0xe0  # bits of sets owned by nobody here
        self.irq_status = 0
        self.log, self.triggers = [], []  # (set, address, data) and whole requests
        self.writes = self.pauses = 0
        # The first and third are sampled at each trigger.
        self.delay = 1          # ticks before each acknowledgement, None never answers
        self.lag = 0            # ticks from completion until the set reads idle
        self.skip = set()       # command indexes completing without a result
        self.stuck = lambda offset, value: False
        self.dead = False

    @property
    def applied(self):
        return [entry[1:] for entry in self.log]

    def tick(self):
        self.pauses += 1
        for number, s in enumerate(self.sets):
            if s.running and s.delay is not None:
                s.wait_ticks -= 1
                if s.wait_ticks <= 0:
                    self.finish_one(number, s)
            elif s.busy and not s.running and s.settle is not None:
                s.settle -= 1
                s.busy = s.settle > 0

    def finish_one(self, number, s):
        i = s.running.pop(0)
        self.log.append((number, *s.commands[i][1:3]))
        if i not in s.skip:
            s.commands[i][3] = DONE
        s.wait_ticks = s.delay
        if not s.running:
            self.irq_status |= 1 << number
            s.settle = self.lag
            s.busy = self.lag > 0

    def drain(self):
        for number, s in enumerate(self.sets):
            while s.running:
                self.finish_one(number, s)
            if s.settle is not None:
                s.busy = False

    def locate(self, offset):
        number, inner = divmod(offset - 0xd00, 0x2a0)
        if number not in range(8):
            raise Violation(f"access to {offset:#x}")
        return number, self.sets[number], inner

    def read(self, offset):
        if self.dead:
            return ONES
        if offset in (0, 0xc):
            return self.id if offset == 0 else self.config
        if offset in (0xd00, 0xd04):
            return self.irq_enable if offset == 0xd00 else self.irq_status
        number, s, inner = self.locate(offset)
        if number > 2:
            raise Violation(f"read of set {number}")
        if inner in (0x20, 0x24, 0x28, 0x2c):
            return {0x20: s.wait, 0x24: s.control, 0x28: 0 if s.busy else 1, 0x2c: s.enable}[inner]
        i, field = divmod(inner - 0x34, 24)
        if i not in range(16) or field not in (0, 4, 8, 12):
            raise Violation(f"read of {offset:#x}")
        return s.commands[i][field // 4]

    def write(self, offset, value):
        self.writes += 1
        if self.dead or self.stuck(offset, value):
            return
        if offset == 0xd00:
            if (value ^ self.irq_enable) & ~7:
                raise Violation("foreign interrupt enable changed")
            self.irq_enable = value
            return
        if offset == 0xd08:
            for number in range(8):
                if value >> number & 1 and (number > 2 or self.sets[number].busy and self.sets[number].running):
                    raise Violation(f"interrupt clear for set {number}")
            self.irq_status &= ~value
            return
        number, s, inner = self.locate(offset)
        if number > 2:
            raise Violation(f"write to set {number}")
        if s.running:
            raise Violation(f"write to running set {number}")
        if inner == 0x24:
            self.set_control(number, s, value)
        elif inner == 0x20:
            s.wait = value
        elif inner == 0x2c:
            s.enable = value
        else:
            i, field = divmod(inner - 0x34, 24)
            if i not in range(16) or field not in (0, 4, 8) or s.control & TRIGGER:
                raise Violation(f"write to {offset:#x}")
            s.commands[i][field // 4] = value

    def set_control(self, number, s, value):
        if value & ~(ACTIVE | TRIGGER):
            raise Violation("unknown control bits")
        if s.control & TRIGGER and not value & ACTIVE:
            raise Violation("mode cleared together with its trigger")
        fire = value & TRIGGER and not s.control & TRIGGER
        if fire and not s.control & ACTIVE:
            raise Violation("trigger without a separate mode write")
        s.control = value
        if not fire:
            return
        chosen = [i for i in range(32) if s.enable >> i & 1]
        if not chosen or s.wait != s.enable or chosen[-1] >= self.config >> 27 or s.busy:
            raise Violation("bad trigger")
        if self.irq_status >> number & 1 or not self.irq_enable >> number & 1:
            raise Violation("trigger with a stale or masked completion")
        if any(s.commands[i][0] != 0x10108 for i in chosen):
            raise Violation("command without a response request")
        moving = [t.commands[i][1] for t in self.sets for i in t.running]
        if any(same(s.commands[i][1], a) for i in chosen for a in moving):
            raise Violation("resource in flight twice")
        for i in chosen:
            s.commands[i][3] = 0
        s.running, s.busy, s.settle = chosen, True, 0
        self.triggers.append([tuple(s.commands[i][1:3]) for i in chosen])
        s.delay, s.skip, s.wait_ticks = self.delay, self.skip, self.delay


class Rsc(Bridge):
    source, harness = "Rsc.c", "rsc.c"

    def attach(self, device, polls=POLLS, expected=OK):
        self.start(device)
        self.assertEqual(self.call("o", polls), [expected])
        self.assertEqual(device.writes, 0)
        return device

    def vote(self, commands, count=None):
        """Every result must agree with what the device saw during the call."""
        device = self.device
        triggers, applied = len(device.triggers), len(device.log)
        owner = [bool(s.running) for s in device.sets]
        status, = self.call("v", len(commands) if count is None else count, len(commands),
                            *(number for command in commands for number in command))
        sent = device.triggers[triggers:]
        self.assertEqual(sent, [list(commands)] if status in (OK, UNKNOWN) else [])
        if status == OK:
            # Late commands of older requests may interleave from other sets.
            fresh = device.log[applied:]
            used = {entry[0] for entry in fresh if not owner[entry[0]]}
            self.assertEqual(len(used), 1)
            self.assertEqual([entry[1:] for entry in fresh if entry[0] in used], list(commands))
        return status

    def test_identification(self):
        self.attach(Device())
        for version in range(256):
            self.device = Device(version=version)
            known = version in (3, 4)
            self.assertEqual(self.call("o", POLLS), [OK if known else UNSUPPORTED])
            # A failed identification leaves the controller closed.
            self.assertEqual(self.vote(L10B_OFF), OK if known else ARGUMENT)
            self.assertEqual(bool(self.device.writes), known)
        for sets, depth, expected in ((8, 16, OK), (32, 3, OK), (7, 16, UNSUPPORTED), (4, 16, UNSUPPORTED),
                                      (33, 16, UNSUPPORTED), (8, 2, UNSUPPORTED), (8, 17, UNSUPPORTED)):
            self.attach(Device(sets=sets, depth=depth), expected=expected)
        dead = Device()
        dead.dead = True
        self.attach(dead, expected=UNSUPPORTED)

    def test_normal_votes(self):
        for version in (3, 4):
            device = self.attach(Device(version=version))
            for commands in (L10B_ON, CX, L10B_OFF, L10B_ON, L5M_ON):
                self.assertEqual(self.vote(commands), OK)
                self.assertEqual(device.sets[0].control, 0)
                self.assertEqual((device.sets[0].enable, device.irq_status), (0, 0))
            self.assertEqual(device.applied, L10B_ON + CX + L10B_OFF + L10B_ON + L5M_ON)
        self.attach(Device(), polls=16)
        self.assertEqual(self.vote([(0x50000 + 4*i, i) for i in range(16)]), OK)

    def test_arguments(self):
        device = self.attach(Device(depth=4))
        for commands, count in (([], 0), ([], 1), (L10B_ON, 0), ([(0x50000 + 4*i, 0) for i in range(5)], None),
                                ([(0, 1)], None), ([(0x40a02, 1)], None), ([(0x20a00, 1)], None),
                                ([(0x60a00, 1)], None), ([*L10B_ON, (0, 0)], None)):
            self.assertEqual(self.vote(commands, count), ARGUMENT)
        self.assertEqual((device.writes, device.pauses), (0, 0))

    def test_leftovers_from_firmware(self):
        device = self.attach(Device())
        for s in device.sets[:3]:
            s.control, s.enable, s.wait = ACTIVE | TRIGGER, 0xffff, 0xffff
            s.commands = [[0x10108, 0x40a00, 9, DONE] for _ in range(16)]
        device.irq_status = 0xff
        device.delay = None
        # Old results and a pending completion must not acknowledge a new vote.
        self.assertEqual(self.vote(L10B_ON), UNKNOWN)
        self.assertEqual(device.irq_status, 0xfe)
        device.drain()
        device.delay = 1
        self.assertEqual(self.vote(L10B_ON), OK)

    def test_timeout_is_not_reported_as_success(self):
        device = self.attach(Device())
        device.delay = None
        self.assertEqual(self.vote(L10B_ON), UNKNOWN)
        self.assertEqual(device.pauses, POLLS)
        writes = device.writes
        # The rail stays unresolved for every register it owns.
        for commands in (L10B_ON, L10B_OFF, [(0x40a08, 7)], [*CX, *L10B_OFF]):
            self.assertEqual(self.vote(commands), BUSY)
        self.assertEqual(device.writes, writes)
        # Another resource continues in the next set.
        device.delay = 1
        self.assertEqual(self.vote(L5M_ON), OK)
        self.assertEqual(device.log, [(1, *command) for command in L5M_ON])

    def test_registers_of_one_resource(self):
        device = self.attach(Device())
        device.delay = None
        self.assertEqual(self.vote(L10B_OFF), UNKNOWN)
        self.assertEqual(self.vote(CX), UNKNOWN)
        device.delay = 1
        # A regulator owns four registers, a power rail only one.
        for offset in range(0, 16, 4):
            self.assertEqual(self.vote([(0x40a00 + offset, 1)]), BUSY)
        for address in (0x409fc, 0x40a10, 0x3000c, 0x30014):
            self.assertEqual(self.vote([(address, 1)]), OK)

    def test_late_completion(self):
        device = self.attach(Device())
        device.delay = None
        self.assertEqual(self.vote(L10B_ON), UNKNOWN)
        device.drain()
        self.assertEqual(device.applied, L10B_ON)
        device.delay = 1
        # The set and the rail are usable again and nothing was sent twice.
        self.assertEqual(self.vote(L10B_OFF), OK)
        self.assertEqual(device.triggers, [L10B_ON, L10B_OFF])
        self.assertEqual(device.sets[1].enable, 0)

    def test_incomplete_acknowledgement(self):
        for missing in range(3):
            device = self.attach(Device())
            device.skip = {missing}
            self.assertEqual(self.vote(L10B_ON), UNKNOWN)
            self.assertEqual(self.vote(L10B_OFF), BUSY)
            device.sets[0].commands[missing][3] = DONE
            device.skip = set()
            self.assertEqual(self.vote(L10B_OFF), OK)

    def test_bus_lost_after_trigger(self):
        device = self.attach(Device())
        original = device.set_control

        def lose(number, s, value):
            original(number, s, value)
            device.dead = bool(value & TRIGGER)
        device.set_control = lose
        self.assertEqual(self.vote(L10B_ON), UNKNOWN)
        self.assertEqual(self.vote(L10B_ON), BUSY)
        self.assertEqual(len(device.triggers), 1)

    def test_bus_lost_before_vote(self):
        device = self.attach(Device())
        device.dead = True
        self.assertEqual(self.vote(L10B_ON), BUSY)
        self.assertEqual(device.writes, 0)
        device.dead = False
        self.assertEqual(self.vote(L10B_ON), OK)
        self.assertEqual(device.log[0][0], 0)

    def test_all_sets_occupied(self):
        device = self.attach(Device())
        device.delay = None
        rails = [[(0x40000 + 0x100*i, 1000)] for i in range(4)]
        self.assertEqual([self.vote(rail) for rail in rails], [UNKNOWN, UNKNOWN, UNKNOWN, BUSY])
        device.drain()
        device.delay = 1
        self.assertEqual([self.vote(rail) for rail in rails], [OK] * 4)

    def test_foreign_activity(self):
        for number in range(3):
            device = self.attach(Device())
            device.sets[number].busy = True
            device.sets[number].settle = None
            self.assertEqual(self.vote(L10B_ON), BUSY)
            self.assertEqual((device.writes, device.pauses), (0, POLLS))
            device.sets[number].busy = False
            self.assertEqual(self.vote(L10B_ON), OK)

    def test_slow_idle(self):
        device = self.attach(Device())
        device.lag = POLLS - 1
        for _ in range(5):
            self.assertEqual(self.vote(L10B_ON), OK)

    def test_deadline(self):
        # Three commands finish on tick 6, exactly the last allowed read.
        for delay, expected in ((2, OK), (3, UNKNOWN)):
            device = self.attach(Device())
            device.delay = delay
            self.assertEqual(self.vote(L10B_ON), expected)
            self.assertEqual(device.pauses, POLLS)

    def test_refused_writes(self):
        """A write that does not stick before the trigger must stop the vote."""
        base = [0xd00, *(0xd00 + x for x in (0x20, 0x24, 0x2c, 0x34, 0x38, 0x3c, 0x4c, 0x50, 0x54, 0x64, 0x68, 0x6c))]
        for offset in base:
            device = self.attach(Device())
            device.stuck = lambda at, value, offset=offset: at == offset
            self.assertEqual(self.vote(L10B_ON), FAULT, hex(offset))
            self.assertEqual(device.triggers, [])
            # Only the interrupt enable is shared by the sets.
            if offset != 0xd00:
                self.assertEqual(self.vote(L10B_ON), OK)
                self.assertEqual(device.sets[0].enable & device.sets[0].control >> 24, 0)
            else:
                self.assertEqual([self.vote(L10B_ON) for _ in range(4)], [FAULT] * 4)
        device = self.attach(Device())
        device.irq_status = 1
        device.stuck = lambda at, value: at == 0xd08
        self.assertEqual(self.vote(L10B_ON), FAULT)
        self.assertEqual(device.triggers, [])

    def test_cleanup_failure_after_success(self):
        """The vote took effect, so it stays a success. The set is retired."""
        for offset in (0xd24, 0xd2c, 0xd20, 0xd08):
            device = self.attach(Device())
            device.stuck = lambda at, value, offset=offset, d=device: at == offset and bool(d.applied)
            self.assertEqual(self.vote(L10B_ON), OK)
            device.stuck = lambda at, value: False
            self.assertEqual(self.vote(L10B_OFF), OK)
            self.assertEqual(device.sets[1].commands[0][1], 0x40a04)

    def test_random_sequences(self):
        rng = random.Random(897526)
        seen = dict.fromkeys(range(6), 0)
        rails = [[(0x40000 + 0x100*i, 1800), (0x40008 + 0x100*i, 5), (0x40004 + 0x100*i, 1)] for i in range(5)]
        levels = [[(0x30000 + 0x10*i, i + 1)] for i in range(3)]
        for _ in range(60):
            device = self.attach(Device(version=rng.choice((3, 4))))
            for _ in range(40):
                device.delay = rng.choice((0, 1, 1, 1, 2, 3, 9, None))
                device.lag = rng.choice((0, 0, 1, 3))
                device.skip = {rng.randrange(3)} if not rng.randrange(12) else set()
                if not rng.randrange(10):
                    bad = 0xd00 + 0x2a0*rng.randrange(3) + rng.choice((0x20, 0x24, 0x2c, 0x34, 0x38, 0x3c))
                    device.stuck = lambda at, value, bad=bad: at == bad
                else:
                    device.stuck = lambda at, value: False
                commands = rng.choice(rails + levels)
                if len(commands) == 3 and rng.randrange(2):
                    commands = [(commands[2][0], 0)]
                seen[self.vote(commands)] += 1
                if not rng.randrange(3):
                    device.drain()
                if not rng.randrange(20):
                    for s in device.sets[:3]:
                        if not s.running:
                            for command in s.commands:
                                command[3] = DONE
            self.doCleanups()
        for status in (OK, BUSY, FAULT, UNKNOWN):
            self.assertGreater(seen[status], 20, seen)
        self.assertEqual(seen[ARGUMENT] + seen[UNSUPPORTED], 0)

    def test_unreadable_result(self):
        """The status bit alone does not prove that a command was accepted."""
        device = self.attach(Device())
        original = device.read
        results = {0xd00 + 0x2a0*s + 0x40 + 24*c for s in range(3) for c in range(16)}
        device.read = lambda offset: ONES if offset in results else original(offset)
        self.assertEqual(self.vote(CX), UNKNOWN)

    def test_single_bad_read(self):
        """Damage each read of a vote once."""
        results = set()
        for command in (CX, L10B_ON):
            for bad in range(200):
                device = self.attach(Device())
                original, reads = device.read, [0]

                def read(offset, bad=bad, original=original, reads=reads):
                    reads[0] += 1
                    value = original(offset)
                    return ONES if reads[0] == bad + 1 else value
                device.read = read
                status = self.vote(command)
                results.add(status)
                if status == OK:
                    self.assertEqual(device.applied, command)
                elif status != UNKNOWN:
                    self.assertEqual(device.applied, [])
                if reads[0] <= bad:
                    break
                # The controller stays usable.
                device.read = original
                device.drain()
                self.assertEqual(self.vote(command), OK, bad)
                self.assertEqual(device.irq_enable & ~7, 0xe0)
            else:
                self.fail("the vote never ended")
        self.assertIn(FAULT, results)


if __name__ == "__main__":
    unittest.main()
