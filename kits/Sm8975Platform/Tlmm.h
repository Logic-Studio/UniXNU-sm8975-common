// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

// Pin multiplexing, levels and edge interrupts of the TLMM.
#pragma once
#include "Io.h"

#ifdef __cplusplus
extern "C" {
#endif

enum { SM8975_PINS = 226 };

enum Sm8975Pull { SM8975_PULL_NONE = 0, SM8975_PULL_DOWN = 1, SM8975_PULL_UP = 3 };
enum Sm8975Drive { SM8975_PIN_INPUT, SM8975_PIN_LOW, SM8975_PIN_HIGH };

struct Sm8975Pin {
    uint8_t function;   // 0 is GPIO, 1 to 10 select a peripheral
    uint8_t milliamps;  // 2 to 16 in steps of 2
    enum Sm8975Pull pull;
    enum Sm8975Drive drive;  // a peripheral drives its own pin, so use INPUT
};

// Private to the kit.
struct Sm8975Tlmm {
    struct Sm8975Io io;
    const uint8_t *pins;
    unsigned count;
};

// Offsets are relative to the TLMM at 0xf000000. Some pins belong to the secure
// world and touching them can stop the system. The board therefore lists the
// pins it has traced, and every other pin is refused without an access. The
// list must outlive the instance.
bool sm8975_tlmm_open(struct Sm8975Tlmm *tlmm, const struct Sm8975Io *io, const uint8_t *pins, unsigned count);

// An output level is latched before the pin starts to drive it.
bool sm8975_pin_set(const struct Sm8975Tlmm *tlmm, unsigned pin, const struct Sm8975Pin *config);
// Change the level of a pin that is already a GPIO output.
bool sm8975_pin_write(const struct Sm8975Tlmm *tlmm, unsigned pin, bool high);
bool sm8975_pin_read(const struct Sm8975Tlmm *tlmm, unsigned pin, bool *high);

// Route an edge of a GPIO input to the application processor. Older edges are
// discarded, so read the level after arming. Acknowledge before servicing the
// device, otherwise an edge during the service is lost.
bool sm8975_pin_arm(const struct Sm8975Tlmm *tlmm, unsigned pin, bool falling);
bool sm8975_pin_disarm(const struct Sm8975Tlmm *tlmm, unsigned pin);
bool sm8975_pin_pending(const struct Sm8975Tlmm *tlmm, unsigned pin, bool *pending);
bool sm8975_pin_acknowledge(const struct Sm8975Tlmm *tlmm, unsigned pin);

#ifdef __cplusplus
}
#endif
