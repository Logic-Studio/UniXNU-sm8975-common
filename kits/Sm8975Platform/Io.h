// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

// Register access supplied by the owner of a mapped block.
#pragma once
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Accesses must reach the device in program order. Each wait reads at most
// polls + 1 times with one pause between reads. The owner serializes all calls
// that share a block and must be allowed to block in pause.
struct Sm8975Io {
    void *context;
    uint32_t (*read32)(void *context, uint32_t offset);
    void (*write32)(void *context, uint32_t offset, uint32_t value);
    void (*pause)(void *context);
    uint32_t polls;
};

// The rest is internal to the kit.
static inline bool sm8975_io_bind(struct Sm8975Io *to, const struct Sm8975Io *from)
{
    if (!from || !from->read32 || !from->write32 || !from->pause || !from->polls) return false;
    // Assigned one by one because a structure copy may call memcpy.
    to->context = from->context;
    to->read32 = from->read32;
    to->write32 = from->write32;
    to->pause = from->pause;
    to->polls = from->polls;
    return true;
}

static inline uint32_t sm8975_get(const struct Sm8975Io *io, uint32_t offset)
{
    return io->read32(io->context, offset);
}

static inline void sm8975_put(const struct Sm8975Io *io, uint32_t offset, uint32_t value)
{
    io->write32(io->context, offset, value);
}

// An unclocked or unmapped block reads as all ones and never matches.
static inline bool sm8975_reaches(const struct Sm8975Io *io, uint32_t offset, uint32_t mask, uint32_t want)
{
    for (uint32_t i = 0;; ++i) {
        const uint32_t value = sm8975_get(io, offset);
        if (value != UINT32_MAX && (value & mask) == want) return true;
        if (i == io->polls) return false;
        io->pause(io->context);
    }
}

static inline bool sm8975_set(const struct Sm8975Io *io, uint32_t offset, uint32_t value)
{
    sm8975_put(io, offset, value);
    return sm8975_reaches(io, offset, UINT32_MAX, value);
}

#ifdef __cplusplus
}
#endif
