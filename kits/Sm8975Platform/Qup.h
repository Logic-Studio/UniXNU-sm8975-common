// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

// Clocks of the serial engines behind QUP wrapper 4.
#pragma once
#include "Io.h"

#ifdef __cplusplus
extern "C" {
#endif

enum { SM8975_QUP4_ENGINES = 2 };  // 0 at 0x1a80000, 1 at 0x1a84000

// Private to the kit. One instance owns every wrapper 4 vote of the kernel.
struct Sm8975Qup4 {
    struct Sm8975Io io;
    uint32_t added;   // votes that were not already set by the firmware
    unsigned active;  // engines in use
};

struct Sm8975QupRate {
    uint8_t level;        // SE_GENI_CLK_SEL
    uint32_t source_hz;   // rate of that level
    uint32_t serial_hz;   // resulting bus rate, never above the request
};

// Offsets are relative to the GCC. No register is accessed.
bool sm8975_qup4_open(struct Sm8975Qup4 *qup, const struct Sm8975Io *io);

// The QUP4 bandwidth vote must be acknowledged first because it feeds the core
// clocks. True means that all five clocks run, so the engine registers may be
// accessed. On failure the votes added by the call are withdrawn. Call off to
// confirm that. A repeated call restores and checks the votes.
bool sm8975_qup4_on(struct Sm8975Qup4 *qup, unsigned engine);

// Stop using the engine first. The wrapper stays on for the other engine and
// firmware votes stay in place. False means that a vote may remain, so call
// again. An engine that is already off is accepted.
bool sm8975_qup4_off(struct Sm8975Qup4 *qup, unsigned engine);

// Read the frequency levels prepared by the firmware and select one for a bus
// rate. The ceiling follows from the lower of the CX and MX votes: 60 MHz at
// level 56, 75 MHz at 64 and 120 MHz at 128. Nothing is written.
bool sm8975_qup4_rate(const struct Sm8975Qup4 *qup, unsigned engine, uint32_t serial_hz, uint32_t ceiling_hz,
                      unsigned oversampling, struct Sm8975QupRate *out);

#ifdef __cplusplus
}
#endif
