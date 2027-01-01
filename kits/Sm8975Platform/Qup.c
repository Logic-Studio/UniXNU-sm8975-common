// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

#include "Qup.h"

enum {
    // The application processor's vote register is shared with other wrappers.
    VOTES = 0x52018, WRAPPER = 0xfu << 22, ENGINE_BIT = 26,
    NOC_STATE = 7 << 28, NOC_ON = 2 << 28, HARDWARE_GATED = 1 << 1,
    // Per engine: branch, then the root clock with its level tables.
    ENGINE = 0xa9004, ENGINE_BYTES = 0x13c, ROOT = 0x10,
    LEVEL_CONTROL = ROOT + 0x14, LEVEL_CONFIG = ROOT + 0x1c, LEVEL_M = ROOT + 0x5c, LEVEL_N = ROOT + 0x9c,
    LEVELS = 8, DIVIDER_MAX = 0xfff
};

static const uint32_t CLOCK_OFF = 1u << 31;
static const uint32_t bus_branches[] = {0x23548, 0x2354c};    // M_AHB and S_AHB
static const uint32_t core_branches[] = {0x23550, 0x23564};   // CORE and CORE_2X

static bool usable(const struct Sm8975Qup4 *q, unsigned engine)
{
    return q && q->io.read32 && engine < SM8975_QUP4_ENGINES;
}

// A hardware gated bus clock may stop between accesses while its vote holds.
// All ones come from a dead bus and never count as running.
static bool runs(const struct Sm8975Io *io, uint32_t branch, bool gated)
{
    for (uint32_t i = 0;; ++i) {
        const uint32_t value = sm8975_get(io, branch);
        if (value != UINT32_MAX && (value < CLOCK_OFF || (value & NOC_STATE) == NOC_ON ||
                                    (gated && value & HARDWARE_GATED))) return true;
        if (i == io->polls) return false;
        io->pause(io->context);
    }
}

bool sm8975_qup4_open(struct Sm8975Qup4 *q, const struct Sm8975Io *io)
{
    if (!q) return false;
    q->io.read32 = 0;
    q->added = q->active = 0;
    return sm8975_io_bind(&q->io, io);
}

bool sm8975_qup4_on(struct Sm8975Qup4 *q, unsigned engine)
{
    if (!usable(q, engine)) return false;
    const struct Sm8975Io *io = &q->io;
    const uint32_t before = sm8975_get(io, VOTES), wanted = WRAPPER | 1u << (ENGINE_BIT + engine);
    if (before == UINT32_MAX) return false;
    if (sm8975_set(io, VOTES, before | wanted) && runs(io, bus_branches[0], true) &&
        runs(io, bus_branches[1], true) && runs(io, core_branches[0], false) &&
        runs(io, core_branches[1], false) && runs(io, ENGINE + ENGINE_BYTES*engine, false)) {
        q->added |= wanted & ~before;
        q->active |= 1u << engine;
        return true;
    }
    // Remember votes that cannot be withdrawn now. They must not pass for
    // firmware votes later.
    if (!sm8975_set(io, VOTES, before)) q->added |= wanted & ~before;
    return false;
}

bool sm8975_qup4_off(struct Sm8975Qup4 *q, unsigned engine)
{
    if (!usable(q, engine)) return false;
    const unsigned active = q->active & ~(1u << engine);
    const uint32_t before = sm8975_get(&q->io, VOTES);
    const uint32_t drop = (1u << (ENGINE_BIT + engine) | (active ? 0 : WRAPPER)) & q->added;
    if (before == UINT32_MAX || !sm8975_set(&q->io, VOTES, before & ~drop)) return false;
    q->added &= ~drop;
    q->active = active;
    return true;
}

// Zero marks a level whose source rate is unknown or whose fraction is invalid.
static uint32_t level_rate(const struct Sm8975Io *io, uint32_t base, unsigned level)
{
    const uint32_t config = sm8975_get(io, base + LEVEL_CONFIG + 4*level);
    const unsigned source = (config >> 8) & 7, divider = config & 0x1f;
    uint64_t hz = source == 0 ? 19200000 : source == 1 ? 600000000 : source == 6 ? 300000000 : 0;
    if (divider) hz = 2*hz / (divider + 1);
    if ((config >> 12) & 3) {
        const uint32_t m = sm8975_get(io, base + LEVEL_M + 4*level) & 0xffff;
        const uint32_t n = (~sm8975_get(io, base + LEVEL_N + 4*level) & 0xffff) + m;
        if (!m || m == n) return 0;
        hz = hz * m / n;
    }
    return (uint32_t)hz;
}

bool sm8975_qup4_rate(const struct Sm8975Qup4 *q, unsigned engine, uint32_t serial_hz, uint32_t ceiling_hz,
                      unsigned oversampling, struct Sm8975QupRate *out)
{
    if (!usable(q, engine) || !serial_hz || !out || !oversampling || oversampling > 32) return false;
    const uint32_t base = ENGINE + ENGINE_BYTES*engine, control = sm8975_get(&q->io, base + LEVEL_CONTROL);
    // Without level control the selector in the serial engine has no effect.
    if (control == UINT32_MAX || !(control & 1)) return false;
    struct Sm8975QupRate best = {0, 0, 0};
    for (unsigned level = 0; level < LEVELS; ++level) {
        const uint32_t source = level_rate(&q->io, base, level);
        if (!source || source > ceiling_hz) continue;
        const uint64_t step = (uint64_t)oversampling * serial_hz, divider = (source + step - 1) / step;
        if (divider > DIVIDER_MAX) continue;
        const uint32_t actual = (uint32_t)(source / (oversampling * divider));
        if (actual > best.serial_hz || (actual == best.serial_hz && source < best.source_hz)) {
            best.level = (uint8_t)level;
            best.source_hz = source;
            best.serial_hz = actual;
        }
    }
    if (!best.serial_hz) return false;
    out->level = best.level;
    out->source_hz = best.source_hz;
    out->serial_hz = best.serial_hz;
    return true;
}
