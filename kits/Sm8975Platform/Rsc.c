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

static uint32_t get(const struct Sm8975Rsc *r, uint32_t offset)
{
    return r->io.read32(r->io.context, offset);
}

static void put(const struct Sm8975Rsc *r, uint32_t offset, uint32_t value)
{
    r->io.write32(r->io.context, offset, value);
}

static bool reaches(const struct Sm8975Rsc *r, uint32_t offset, uint32_t mask, uint32_t want)
{
    for (uint32_t i = 0;; ++i) {
        if ((get(r, offset) & mask) == want) return true;
        if (i == r->io.polls) return false;
        r->io.pause(r->io.context);
    }
}

static bool set(const struct Sm8975Rsc *r, uint32_t offset, uint32_t value)
{
    put(r, offset, value);
    return reaches(r, offset, UINT32_MAX, value);
}

// An unclocked or unmapped block reads as all ones and proves nothing.
static bool idle(const struct Sm8975Rsc *r, unsigned slot)
{
    for (uint32_t i = 0;; ++i) {
        const uint32_t value = get(r, IDLE + SET_BYTES*slot);
        if (value && value != UINT32_MAX) return true;
        if (i == r->io.polls) return false;
        r->io.pause(r->io.context);
    }
}

static bool acknowledged(const struct Sm8975Rsc *r, unsigned slot)
{
    if (!(get(r, IRQ_STATUS) & 1u << slot)) return false;
    for (unsigned i = 0; i < r->slots[slot].count; ++i) {
        const uint32_t value = get(r, RESULT + SET_BYTES*slot + COMMAND_BYTES*i);
        if (value == UINT32_MAX || (value & RESULT_DONE) != RESULT_DONE) return false;
    }
    return true;
}

// The trigger must drop before the mode. A trigger left set can raise a false
// completion after a low power state.
static bool quiesce(const struct Sm8975Rsc *r, unsigned slot)
{
    const uint32_t base = SET_BYTES*slot, control = get(r, CONTROL + base) & ~(uint32_t)CONTROL_TRIGGER;
    if (!set(r, CONTROL + base, control) || !set(r, CONTROL + base, control & ~(uint32_t)CONTROL_ACTIVE) ||
        !set(r, ENABLE + base, 0) || !set(r, WAIT + base, 0)) return false;
    put(r, IRQ_CLEAR, 1u << slot);
    return reaches(r, IRQ_STATUS, 1u << slot, 0);
}

static bool program(const struct Sm8975Rsc *r, unsigned slot, const struct Sm8975Command *commands, unsigned count)
{
    const uint32_t base = SET_BYTES*slot, mask = (1u << count) - 1;
    if (!quiesce(r, slot) || !set(r, IRQ_ENABLE, get(r, IRQ_ENABLE) | 1u << slot)) return false;
    for (unsigned i = 0; i < count; ++i) {
        const uint32_t at = base + COMMAND_BYTES*i;
        if (!set(r, MESSAGE + at, MESSAGE_WRITE) || !set(r, ADDRESS + at, commands[i].address) ||
            !set(r, DATA + at, commands[i].value)) return false;
    }
    return set(r, WAIT + base, mask) && set(r, ENABLE + base, mask) && set(r, CONTROL + base, CONTROL_ACTIVE);
}

static unsigned kind(uint32_t address) { return (address >> 16) & 7; }

// The four registers of a VRM resource must not be in flight in two sets.
static bool same_resource(uint32_t a, uint32_t b)
{
    return a == b || (kind(a) == SM8975_VRM && !((a ^ b) & 0xffff0));
}

enum Sm8975RscStatus sm8975_rsc_open(struct Sm8975Rsc *r, const struct Sm8975RscIo *io)
{
    if (!r || !io || !io->read32 || !io->write32 || !io->pause || !io->polls)
        return SM8975_RSC_ARGUMENT;
    r->commands = 0;
    const uint32_t version = (io->read32(io->context, DRV_ID) >> 16) & 0xff;
    if (version != 3 && version != 4) return SM8975_RSC_UNSUPPORTED;
    const uint32_t config = io->read32(io->context, DRV_CONFIG);
    const unsigned sets = (config >> 12) & 0x3f, commands = config >> 27;
    if (sets < DRV_SETS || sets > 32 || commands < SM8975_VRM_COMMANDS || commands > SM8975_RSC_COMMANDS)
        return SM8975_RSC_UNSUPPORTED;
    // Assigned one by one because a structure copy may call memcpy.
    r->io.context = io->context;
    r->io.read32 = io->read32;
    r->io.write32 = io->write32;
    r->io.pause = io->pause;
    r->io.polls = io->polls;
    for (unsigned s = 0; s < SM8975_RSC_SLOTS; ++s) r->slots[s].state = FREE;
    r->commands = commands;
    return SM8975_RSC_OK;
}

enum Sm8975RscStatus sm8975_rsc_vote(struct Sm8975Rsc *r, const struct Sm8975Command *commands, unsigned count)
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
    put(r, CONTROL + SET_BYTES*slot, CONTROL_ACTIVE | CONTROL_TRIGGER);
    if (!reaches(r, IRQ_STATUS, 1u << slot, 1u << slot) || !acknowledged(r, slot)) return SM8975_RSC_UNKNOWN;
    r->slots[slot].state = quiesce(r, slot) ? FREE : BROKEN;
    return SM8975_RSC_OK;
}
