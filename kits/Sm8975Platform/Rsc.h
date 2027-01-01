// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

// Immediate votes through the active command sets of the application RSC.
// All register access goes through the owner's callbacks.
#pragma once
#include "Io.h"
#include "Rpmh.h"

#ifdef __cplusplus
extern "C" {
#endif

enum { SM8975_RSC_SLOTS = 3, SM8975_RSC_COMMANDS = 16 };

enum Sm8975RscStatus {
    SM8975_RSC_OK,           // every command was acknowledged
    // The request was not sent.
    SM8975_RSC_ARGUMENT,
    SM8975_RSC_UNSUPPORTED,  // unknown version or command set layout
    SM8975_RSC_BUSY,         // no free set, foreign activity or an unresolved vote for the resource
    SM8975_RSC_FAULT,        // a register write did not stick, so its set was retired
    // The request was sent but not fully acknowledged. Any prefix may have
    // taken effect, now or later. Never report the resource as on or off.
    SM8975_RSC_UNKNOWN
};

// Private to the kit. Zero initialization is a closed controller.
struct Sm8975Rsc {
    struct Sm8975Io io;
    unsigned commands;
    struct {
        unsigned state, count;
        uint32_t address[SM8975_RSC_COMMANDS];
    } slots[SM8975_RSC_SLOTS];
};

// Identify the controller without writing to it. Offsets are relative to DRV 2
// of the application RSC, not to the RSC itself. Open it once per boot because
// opening again would forget unresolved votes.
enum Sm8975RscStatus sm8975_rsc_open(struct Sm8975Rsc *rsc, const struct Sm8975Io *io);

// Send one ordered request and wait for every acknowledgement. A set that
// times out stays reserved with its resources until the hardware acknowledges it.
enum Sm8975RscStatus sm8975_rsc_vote(struct Sm8975Rsc *rsc, const struct Sm8975Command *commands, unsigned count);

#ifdef __cplusplus
}
#endif
