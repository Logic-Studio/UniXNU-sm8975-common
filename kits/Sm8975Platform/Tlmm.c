// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

#include "Tlmm.h"

enum {
    BANK = 0x100000, PIN_BYTES = 0x1000,
    CONTROL = 0x0, LEVEL = 0x4, INTERRUPT = 0x8, STATUS = 0xc,
    PULL = 3, FUNCTION_SHIFT = 2, FUNCTION = 15 << 2, STRENGTH_SHIFT = 6, STRENGTH = 7 << 6, OUTPUT = 1 << 9,
    SHARED = 1 << 11, OWNED = 1 << 12,   // a pin shared with another processor and its claim
    INPUT_HIGH = 1 << 0, DRIVE_HIGH = 1 << 1,
    IRQ_ENABLE = 1 << 0, IRQ_POLARITY = 1 << 1, IRQ_EDGES = 3 << 2, IRQ_RISING = 1 << 2, IRQ_FALLING = 2 << 2,
    IRQ_DETECT = 1 << 4, IRQ_TARGETS = 7 << 8, IRQ_TARGET = 3 << 8
};

// Returns false before any access unless the board listed the pin. A dead bus
// reads as all ones.
static bool load(const struct Sm8975Tlmm *t, unsigned pin, uint32_t offset, uint32_t *at, uint32_t *value)
{
    if (!t || !t->io.read32) return false;
    unsigned i = 0;
    while (i < t->count && t->pins[i] != pin) ++i;
    if (i == t->count) return false;
    *at = BANK + PIN_BYTES*pin + offset;
    *value = sm8975_get(&t->io, *at);
    return *value != UINT32_MAX;
}

bool sm8975_tlmm_open(struct Sm8975Tlmm *t, const struct Sm8975Io *io, const uint8_t *pins, unsigned count)
{
    if (!t) return false;
    t->io.read32 = 0;
    if (!pins || !count) return false;
    for (unsigned i = 0; i < count; ++i) if (pins[i] >= SM8975_PINS) return false;
    t->pins = pins;
    t->count = count;
    return sm8975_io_bind(&t->io, io);
}

static bool drive(const struct Sm8975Tlmm *t, unsigned pin, bool high)
{
    uint32_t at, value;
    if (!load(t, pin, LEVEL, &at, &value)) return false;
    sm8975_put(&t->io, at, high ? value | DRIVE_HIGH : value & ~(uint32_t)DRIVE_HIGH);
    // The input bit follows the pad and may differ from the value written.
    return sm8975_reaches(&t->io, at, DRIVE_HIGH, high ? DRIVE_HIGH : 0);
}

bool sm8975_pin_set(const struct Sm8975Tlmm *t, unsigned pin, const struct Sm8975Pin *c)
{
    if (!c || c->function > 10 || c->milliamps < 2 || c->milliamps > 16 || c->milliamps % 2 ||
        (c->pull != SM8975_PULL_NONE && c->pull != SM8975_PULL_DOWN && c->pull != SM8975_PULL_UP) ||
        (unsigned)c->drive > SM8975_PIN_HIGH || (c->function && c->drive != SM8975_PIN_INPUT)) return false;
    uint32_t at, value;
    if (!load(t, pin, CONTROL, &at, &value)) return false;
    if (c->drive != SM8975_PIN_INPUT && !drive(t, pin, c->drive == SM8975_PIN_HIGH)) return false;
    value &= ~(uint32_t)(PULL | FUNCTION | STRENGTH | OUTPUT);
    value |= (uint32_t)c->pull | (uint32_t)c->function << FUNCTION_SHIFT |
             (uint32_t)(c->milliamps/2 - 1) << STRENGTH_SHIFT;
    if (c->drive != SM8975_PIN_INPUT) value |= OUTPUT;
    if (value & SHARED) value |= OWNED;
    return sm8975_set(&t->io, at, value);
}

bool sm8975_pin_write(const struct Sm8975Tlmm *t, unsigned pin, bool high)
{
    uint32_t at, value;
    return load(t, pin, CONTROL, &at, &value) && (value & (FUNCTION | OUTPUT)) == OUTPUT && drive(t, pin, high);
}

bool sm8975_pin_read(const struct Sm8975Tlmm *t, unsigned pin, bool *high)
{
    uint32_t at, value;
    if (!high || !load(t, pin, LEVEL, &at, &value)) return false;
    *high = value & INPUT_HIGH;
    return true;
}

bool sm8975_pin_acknowledge(const struct Sm8975Tlmm *t, unsigned pin)
{
    uint32_t at, value;
    if (!load(t, pin, STATUS, &at, &value)) return false;
    sm8975_put(&t->io, at, 0);
    return true;
}

bool sm8975_pin_arm(const struct Sm8975Tlmm *t, unsigned pin, bool falling)
{
    uint32_t at, value;
    if (!load(t, pin, CONTROL, &at, &value) || value & (FUNCTION | OUTPUT)) return false;
    if (!load(t, pin, INTERRUPT, &at, &value)) return false;
    // Changing the detector can latch a false edge. Keep the interrupt masked
    // until that edge has been discarded.
    value &= ~(uint32_t)(IRQ_ENABLE | IRQ_EDGES | IRQ_TARGETS);
    value |= IRQ_TARGET | IRQ_DETECT | IRQ_POLARITY | (falling ? IRQ_FALLING : IRQ_RISING);
    return sm8975_set(&t->io, at, value) && sm8975_pin_acknowledge(t, pin) &&
           sm8975_set(&t->io, at, value | IRQ_ENABLE);
}

bool sm8975_pin_disarm(const struct Sm8975Tlmm *t, unsigned pin)
{
    uint32_t at, value;
    // The detector stays on because switching it can latch a false edge.
    return load(t, pin, INTERRUPT, &at, &value) && sm8975_set(&t->io, at, value & ~(uint32_t)IRQ_ENABLE);
}

bool sm8975_pin_pending(const struct Sm8975Tlmm *t, unsigned pin, bool *pending)
{
    uint32_t at, value;
    if (!pending || !load(t, pin, STATUS, &at, &value)) return false;
    *pending = value & 1;
    return true;
}
