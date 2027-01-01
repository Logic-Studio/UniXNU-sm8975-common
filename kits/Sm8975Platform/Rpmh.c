// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

#include "Rpmh.h"

// Header: version, magic, eight 16-byte slave records, checksum, reserved.
// Record: slave id, entry offset, data offset, count, version, reserved.
// Entry: 8-byte name, two priorities, address, data length, data offset.
// Entry and data offsets count from the end of the header. All little endian.
enum {
    MAGIC = 0x0c0330db, HEADER_BYTES = 144, SLAVES = 8, SLAVE_BYTES = 16,
    ENTRY_BYTES = 24, NAME_BYTES = 8,
    VRM_VOLTAGE = 0, VRM_ENABLE = 4, VRM_MODE = 8, VRM_MAX_MILLIVOLTS = 8191,
    BCM_COMMIT = 1 << 30, BCM_VALID = 1 << 29, BCM_LIMIT = 0x3fff
};

static uint32_t get16(const uint8_t *p) { return p[0] | (uint32_t)p[1] << 8; }
static uint32_t get32(const uint8_t *p) { return get16(p) | get16(p+2) << 16; }

static bool fits(size_t at, size_t length, size_t size)
{
    return at <= size && length <= size - at;
}

static bool addressed(uint32_t address, unsigned kind)
{
    // A VRM resource owns four consecutive registers.
    return address && !(address % (kind == SM8975_VRM ? 16 : 4)) && ((address >> 16) & 7) == kind;
}

// The list may be zero padded. Anything after the padding or out of order
// would make a level index ambiguous.
static unsigned count_levels(const uint8_t *data, size_t length)
{
    if (!length || length % 2 || length > 2 * SM8975_ARC_LEVELS) return 0;
    unsigned count = 1;
    while (2*count < length && get16(data + 2*count) > get16(data + 2*(count-1))) ++count;
    for (size_t i = 2*count; i < length; ++i) if (data[i]) return 0;
    return count;
}

enum Sm8975DbStatus sm8975_cmd_db_find(const uint8_t *db, size_t bytes, const char *name,
                                       struct Sm8975Resource *out)
{
    if (!db || !name || !name[0] || !out) return SM8975_DB_ARGUMENT;
    unsigned size = 0;
    while (size < NAME_BYTES && name[size]) ++size;
    if (name[size]) return SM8975_DB_ARGUMENT;
    if (bytes < HEADER_BYTES || get32(db+4) != MAGIC) return SM8975_DB_ABSENT;

    const uint8_t *match = 0;
    size_t data = 0;
    unsigned kind = 0;
    for (unsigned s = 0; s < SLAVES; ++s) {
        const uint8_t *slave = db + 8 + SLAVE_BYTES*s;
        if (!get16(slave)) break;
        const size_t entries = HEADER_BYTES + get16(slave+2), count = get16(slave+6);
        if (!fits(entries, count * ENTRY_BYTES, bytes)) return SM8975_DB_CORRUPT;
        for (size_t e = 0; e < count; ++e) {
            const uint8_t *entry = db + entries + ENTRY_BYTES*e;
            unsigned i = 0;
            while (i < NAME_BYTES && entry[i] == (i < size ? (uint8_t)name[i] : 0)) ++i;
            if (i < NAME_BYTES) continue;
            if (match) return SM8975_DB_DUPLICATE;
            match = entry;
            data = HEADER_BYTES + get16(slave+4);
            kind = get16(slave);
        }
    }
    if (!match) return SM8975_DB_MISSING;

    const uint32_t address = get32(match+16);
    const size_t length = get16(match+20), at = data + get16(match+22);
    if (kind < SM8975_ARC || kind > SM8975_BCM || !addressed(address, kind) ||
        (length && !fits(at, length, bytes))) return SM8975_DB_CORRUPT;
    const unsigned levels = kind == SM8975_ARC ? count_levels(db + at, length) : 0;
    if (kind == SM8975_ARC && !levels) return SM8975_DB_CORRUPT;
    out->address = address;
    out->kind = (uint8_t)kind;
    out->level_count = (uint8_t)levels;
    for (unsigned i = 0; i < SM8975_ARC_LEVELS; ++i)
        out->levels[i] = i < levels ? (uint16_t)get16(db + at + 2*i) : 0;
    return SM8975_DB_OK;
}

// PMIC mode register values indexed by family and mode. Zero is unsupported.
static const uint8_t modes[][SM8975_MODE_NONE] = {
    [SM8975_PLAIN]     = {0, 0, 0, 0, 0},
    [SM8975_PMIC5_LDO] = {2, 3, 4, 0, 7},
    [SM8975_PMIC7_LDO] = {0, 3, 4, 5, 7},
    [SM8975_HFSMPS]    = {0, 3, 4, 6, 7},
    [SM8975_FTSMPS]    = {0, 3, 0, 0, 7},
    [SM8975_BOB]       = {2, 0, 4, 6, 7}
};

static bool usable(const struct Sm8975Resource *r, unsigned kind)
{
    return r && r->kind == kind && addressed(r->address, kind);
}

unsigned sm8975_vrm_on(const struct Sm8975Resource *r, const struct Sm8975Rail *rail,
                       uint32_t microvolts, enum Sm8975Mode mode, struct Sm8975Command *out)
{
    if (!usable(r, SM8975_VRM) || !rail || !out || !rail->min_uv || rail->min_uv > rail->max_uv ||
        microvolts < rail->min_uv || microvolts > rail->max_uv || microvolts % 1000 ||
        microvolts / 1000 > VRM_MAX_MILLIVOLTS) return 0;
    if ((unsigned)rail->regulator > SM8975_BOB || (unsigned)mode > SM8975_MODE_NONE ||
        (rail->regulator == SM8975_PLAIN) != (mode == SM8975_MODE_NONE)) return 0;
    const uint32_t value = mode == SM8975_MODE_NONE ? 0 : modes[rail->regulator][mode];
    if (mode != SM8975_MODE_NONE && !value) return 0;

    unsigned n = 0;
    out[n].address = r->address + VRM_VOLTAGE;
    out[n++].value = microvolts / 1000;
    if (value) {
        out[n].address = r->address + VRM_MODE;
        out[n++].value = value;
    }
    out[n].address = r->address + VRM_ENABLE;
    out[n++].value = 1;
    return n;
}

unsigned sm8975_vrm_off(const struct Sm8975Resource *r, struct Sm8975Command *out)
{
    if (!usable(r, SM8975_VRM) || !out) return 0;
    out->address = r->address + VRM_ENABLE;
    out->value = 0;
    return 1;
}

unsigned sm8975_arc_vote(const struct Sm8975Resource *r, uint32_t min_level, uint32_t max_level,
                         uint32_t level, struct Sm8975Command *out)
{
    if (!usable(r, SM8975_ARC) || !out || !r->level_count || r->level_count > SM8975_ARC_LEVELS) return 0;
    unsigned i = 0;
    if (!level) {
        if (r->levels[0]) return 0;
    } else {
        if (min_level > max_level || level < min_level || level > max_level) return 0;
        while (i < r->level_count && r->levels[i] < level) ++i;
        if (i == r->level_count || r->levels[i] > max_level) return 0;
    }
    out->address = r->address;
    out->value = i;
    return 1;
}

unsigned sm8975_bcm_vote(const struct Sm8975Resource *r, uint32_t average, uint32_t peak, struct Sm8975Command *out)
{
    if (!usable(r, SM8975_BCM) || !out || average > BCM_LIMIT || peak > BCM_LIMIT) return 0;
    out->address = r->address;
    out->value = BCM_COMMIT | (average || peak ? BCM_VALID : 0) | average << 14 | peak;
    return 1;
}
