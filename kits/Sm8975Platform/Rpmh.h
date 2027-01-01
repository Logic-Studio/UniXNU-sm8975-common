// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

// Command database lookups and RPMh vote encoding.
// Pure computation. The RSC owner submits the commands and tracks completion.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum { SM8975_ARC_LEVELS = 32, SM8975_VRM_COMMANDS = 3 };

// The slave record listing a resource, repeated in bits 18:16 of its address.
enum Sm8975Kind { SM8975_ARC = 3, SM8975_VRM = 4, SM8975_BCM = 5 };

enum Sm8975DbStatus {
    SM8975_DB_OK,
    SM8975_DB_ARGUMENT,
    SM8975_DB_ABSENT,       // too short or wrong magic
    SM8975_DB_CORRUPT,
    SM8975_DB_MISSING,
    SM8975_DB_DUPLICATE
};

struct Sm8975Resource {
    uint32_t address;
    uint8_t kind, level_count;
    uint16_t levels[SM8975_ARC_LEVELS];  // ARC only, strictly ascending
};

// db is a stable private copy of the AOP region. Names have at most eight
// characters. out is written only on success.
enum Sm8975DbStatus sm8975_cmd_db_find(const uint8_t *db, size_t bytes, const char *name,
                                       struct Sm8975Resource *out);

// Regulator families named by the board. PLAIN rails never receive a mode vote.
enum Sm8975Regulator {
    SM8975_PLAIN, SM8975_PMIC5_LDO, SM8975_PMIC7_LDO, SM8975_HFSMPS, SM8975_FTSMPS, SM8975_BOB
};
// Values 0 to 4 match the vendor tree's qcom,init-mode numbering.
enum Sm8975Mode {
    SM8975_MODE_PASS, SM8975_MODE_RET, SM8975_MODE_LPM, SM8975_MODE_AUTO, SM8975_MODE_HPM,
    SM8975_MODE_NONE
};

// Board limits. A rail without known limits must not be described.
struct Sm8975Rail {
    uint32_t min_uv, max_uv;
    enum Sm8975Regulator regulator;
};

struct Sm8975Command { uint32_t address, value; };

// All encoders return the number of commands, or 0 without touching out.
// Send one result as a single ordered request with completion on every
// command. An enabled LDO must never see its old mode or voltage, so the
// enable vote is always last.
unsigned sm8975_vrm_on(const struct Sm8975Resource *resource, const struct Sm8975Rail *rail,
                       uint32_t microvolts, enum Sm8975Mode mode,
                       struct Sm8975Command out[SM8975_VRM_COMMANDS]);
unsigned sm8975_vrm_off(const struct Sm8975Resource *resource, struct Sm8975Command *out);

// Vote for the lowest listed level that satisfies the request. A request above
// the highest listed level fails instead of settling for less. Level 0 drops
// the vote and needs a listed off level.
unsigned sm8975_arc_vote(const struct Sm8975Resource *resource, uint32_t min_level, uint32_t max_level,
                         uint32_t level, struct Sm8975Command *out);

// Vote bandwidth in the units of the resource. Both zero drop the vote. The
// request is committed at once, so send one resource per request.
unsigned sm8975_bcm_vote(const struct Sm8975Resource *resource, uint32_t average, uint32_t peak,
                         struct Sm8975Command *out);

#ifdef __cplusplus
}
#endif
