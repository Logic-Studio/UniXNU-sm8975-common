// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

#include "Rsc.h"

// Major versions 3 and 4 share these offsets. DRV 2 owns eight command sets:
// three active, two sleep, two wake and one fast path. Only the active ones
// are touched here.
enum {
    DRV_ID = 0x00, DRV_CONFIG = 0x0c, DRV_SETS = 8,
    SETS = 0xd00, SET_BYTES = 0x2a0, COMMAND_BYTES = 24,
    IRQ_ENABLE = SETS, IRQ_STATUS = SETS + 0x04, IRQ_CLEAR = SETS + 0x08,
    WAIT = SETS + 0x20, CONTROL = SETS + 0x24, IDLE = SETS + 0x28, ENABLE = SETS + 0x2c,
    MESSAGE = SETS + 0x34, ADDRESS = SETS + 0x38, DATA = SETS + 0x3c, RESULT = SETS + 0x40,
    CONTROL_ACTIVE = 1 << 16, CONTROL_TRIGGER = 1 << 24,
    MESSAGE_WRITE = 1 << 16 | 1 << 8 | 8,  // write, response required, eight bytes
    RESULT_DONE = 1 << 16 | 1 << 8         // issued and completed
};
// SENT covers every set from its trigger until its acknowledgement.
enum { FREE, SENT, BROKEN };

// An unclocked or unmapped block reads as all ones and proves nothing.
static bool idle(const struct Sm8975Rsc *r, unsigned slot)
{
    const struct Sm8975Io *io = &r->io;
    for (uint32_t i = 0;; ++i) {
        const uint32_t value = sm8975_get(io, IDLE + SET_BYTES*slot);
        if (value && value != UINT32_MAX) return true;
        if (i == io->polls) return false;
        io->pause(io->context);
    }
}

static bool acknowledged(const struct Sm8975Rsc *r, unsigned slot)
{
    const struct Sm8975Io *io = &r->io;
    if (!(sm8975_get(io, IRQ_STATUS) & 1u << slot)) return false;
    for (unsigned i = 0; i < r->slots[slot].count; ++i) {
        const uint32_t value = sm8975_get(io, RESULT + SET_BYTES*slot + COMMAND_BYTES*i);
        if (value == UINT32_MAX || (value & RESULT_DONE) != RESULT_DONE) return false;
    }
    return true;
}

// The trigger must drop before the mode. A trigger left set can raise a false
// completion after a low power state.
static bool quiesce(const struct Sm8975Rsc *r, unsigned slot)
{
    const struct Sm8975Io *io = &r->io;
    const uint32_t base = SET_BYTES*slot, before = sm8975_get(io, CONTROL + base);
    const uint32_t control = before & ~(uint32_t)CONTROL_TRIGGER;
    if (before == UINT32_MAX || !sm8975_set(io, CONTROL + base, control) ||
        !sm8975_set(io, CONTROL + base, control & ~(uint32_t)CONTROL_ACTIVE) ||
        !sm8975_set(io, ENABLE + base, 0) || !sm8975_set(io, WAIT + base, 0)) return false;
    sm8975_put(io, IRQ_CLEAR, 1u << slot);
    return sm8975_reaches(io, IRQ_STATUS, 1u << slot, 0);
}

static bool program(const struct Sm8975Rsc *r, unsigned slot, const struct Sm8975Command *commands, unsigned count)
{
    const struct Sm8975Io *io = &r->io;
    const uint32_t base = SET_BYTES*slot, mask = (1u << count) - 1;
    const uint32_t enabled = sm8975_get(io, IRQ_ENABLE);
    // Writing back a failed read would enable the interrupts of other owners.
    if (enabled == UINT32_MAX || !quiesce(r, slot) || !sm8975_set(io, IRQ_ENABLE, enabled | 1u << slot)) return false;
    for (unsigned i = 0; i < count; ++i) {
        const uint32_t at = base + COMMAND_BYTES*i;
        if (!sm8975_set(io, MESSAGE + at, MESSAGE_WRITE) || !sm8975_set(io, ADDRESS + at, commands[i].address) ||
            !sm8975_set(io, DATA + at, commands[i].value)) return false;
    }
    return sm8975_set(io, WAIT + base, mask) && sm8975_set(io, ENABLE + base, mask) &&
           sm8975_set(io, CONTROL + base, CONTROL_ACTIVE);
}

static unsigned kind(uint32_t address) { return (address >> 16) & 7; }

// The four registers of a VRM resource must not be in flight in two sets.
static bool same_resource(uint32_t a, uint32_t b)
{
    return a == b || (kind(a) == SM8975_VRM && !((a ^ b) & 0xffff0));
}

enum Sm8975RscStatus sm8975_rsc_open(struct Sm8975Rsc *r, const struct Sm8975Io *io)
{
    if (!r) return SM8975_RSC_ARGUMENT;
    r->commands = 0;
    if (!sm8975_io_bind(&r->io, io)) return SM8975_RSC_ARGUMENT;
    const uint32_t version = (sm8975_get(&r->io, DRV_ID) >> 16) & 0xff;
    if (version != 3 && version != 4) return SM8975_RSC_UNSUPPORTED;
    const uint32_t config = sm8975_get(&r->io, DRV_CONFIG);
    const unsigned sets = (config >> 12) & 0x3f, commands = config >> 27;
    if (sets < DRV_SETS || sets > 32 || commands < SM8975_VRM_COMMANDS || commands > SM8975_RSC_COMMANDS)
        return SM8975_RSC_UNSUPPORTED;
    for (unsigned s = 0; s < SM8975_RSC_SLOTS; ++s) r->slots[s].state = FREE;
    r->commands = commands;
    return SM8975_RSC_OK;
}

enum Sm8975RscStatus sm8975_rsc_vote(struct Sm8975Rsc *r, const struct Sm8975Command *commands,
                                     unsigned count)
{
    if (!r || !r->commands || !commands || !count || count > r->commands) return SM8975_RSC_ARGUMENT;
    for (unsigned i = 0; i < count; ++i) {
        const uint32_t address = commands[i].address;
        if (address % 4 || kind(address) < SM8975_ARC || kind(address) > SM8975_BCM) return SM8975_RSC_ARGUMENT;
    }

    unsigned slot = SM8975_RSC_SLOTS;
    bool waiting = false;
    for (unsigned s = 0; s < SM8975_RSC_SLOTS; ++s) {
        // A late acknowledgement frees the set. It does not revise the result
        // already returned for that request.
        if (r->slots[s].state == SENT && acknowledged(r, s)) r->slots[s].state = quiesce(r, s) ? FREE : BROKEN;
        if (r->slots[s].state == SENT) {
            waiting = true;
            for (unsigned i = 0; i < r->slots[s].count; ++i)
                for (unsigned j = 0; j < count; ++j)
                    if (same_resource(r->slots[s].address[i], commands[j].address)) return SM8975_RSC_BUSY;
        } else if (r->slots[s].state == FREE) {
            // Activity in a set this owner did not trigger means that another
            // agent drives the controller.
            if (!idle(r, s)) return SM8975_RSC_BUSY;
            if (slot == SM8975_RSC_SLOTS) slot = s;
        }
    }
    if (slot == SM8975_RSC_SLOTS) return waiting ? SM8975_RSC_BUSY : SM8975_RSC_FAULT;

    if (!program(r, slot, commands, count)) {
        r->slots[slot].state = BROKEN;
        return SM8975_RSC_FAULT;
    }
    r->slots[slot].state = SENT;
    r->slots[slot].count = count;
    for (unsigned i = 0; i < count; ++i) r->slots[slot].address[i] = commands[i].address;
    sm8975_put(&r->io, CONTROL + SET_BYTES*slot, CONTROL_ACTIVE | CONTROL_TRIGGER);
    if (!sm8975_reaches(&r->io, IRQ_STATUS, 1u << slot, 1u << slot) || !acknowledged(r, slot))
        return SM8975_RSC_UNKNOWN;
    r->slots[slot].state = quiesce(r, slot) ? FREE : BROKEN;
    return SM8975_RSC_OK;
}
