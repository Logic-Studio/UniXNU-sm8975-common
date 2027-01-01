// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

#include "bridge.h"
#include "Tlmm.h"

static void refused(const struct Sm8975Tlmm *tlmm, unsigned pin)
{
    const struct Sm8975Pin config = {0, 2, SM8975_PULL_NONE, SM8975_PIN_INPUT};
    bool value;
    require(!sm8975_pin_set(tlmm, pin, &config) && !sm8975_pin_write(tlmm, pin, true) &&
            !sm8975_pin_read(tlmm, pin, &value) && !sm8975_pin_arm(tlmm, pin, true) &&
            !sm8975_pin_disarm(tlmm, pin) && !sm8975_pin_pending(tlmm, pin, &value) &&
            !sm8975_pin_acknowledge(tlmm, pin));
}

static void arguments(void)
{
    static const uint8_t pins[] = {48, 225}, beyond[] = {48, 226};
    struct Sm8975Tlmm tlmm = {0};
    const struct Sm8975Io io = bridge(1);
    refused(0, 48);
    refused(&tlmm, 48);
    for (unsigned i = 0; i < 4; ++i) {
        const struct Sm8975Io bad = incomplete(i);
        require(sm8975_tlmm_open(&tlmm, &io, pins, 2) && !sm8975_tlmm_open(&tlmm, &bad, pins, 2));
        refused(&tlmm, 48);
    }
    require(!sm8975_tlmm_open(0, &io, pins, 2) && !sm8975_tlmm_open(&tlmm, 0, pins, 2) &&
            !sm8975_tlmm_open(&tlmm, &io, 0, 2) && !sm8975_tlmm_open(&tlmm, &io, pins, 0) &&
            !sm8975_tlmm_open(&tlmm, &io, beyond, 2));
    refused(&tlmm, 48);
    // No access happens for a pin the board did not list.
    require(sm8975_tlmm_open(&tlmm, &io, pins, 2));
    for (unsigned pin = 0; pin < 600; ++pin) if (pin != 48 && pin != 225) refused(&tlmm, pin);
    require(!sm8975_pin_set(&tlmm, 48, 0) && !sm8975_pin_read(&tlmm, 48, 0) && !sm8975_pin_pending(&tlmm, 48, 0));
}

int main(void)
{
    arguments();
    uint8_t *pins = 0;
    struct Sm8975Tlmm tlmm = {0};
    char op;
    while (scanf(" %c", &op) == 1) {
        const uint32_t first = number();
        bool ok = false, value = false;
        if (op == 'o') {
            const struct Sm8975Io io = bridge(first);
            const unsigned count = number();
            free(pins);
            pins = malloc(count);
            for (unsigned i = 0; i < count; ++i) pins[i] = (uint8_t)number();
            ok = sm8975_tlmm_open(&tlmm, &io, pins, count);
        } else if (op == 's') {
            struct Sm8975Pin config;
            config.function = (uint8_t)number();
            config.milliamps = (uint8_t)number();
            config.pull = (enum Sm8975Pull)number();
            config.drive = (enum Sm8975Drive)number();
            ok = sm8975_pin_set(&tlmm, first, &config);
        } else if (op == 'w') {
            ok = sm8975_pin_write(&tlmm, first, number());
        } else if (op == 'r') {
            ok = sm8975_pin_read(&tlmm, first, &value);
        } else if (op == 'a') {
            ok = sm8975_pin_arm(&tlmm, first, number());
        } else if (op == 'd') {
            ok = sm8975_pin_disarm(&tlmm, first);
        } else if (op == 'p') {
            ok = sm8975_pin_pending(&tlmm, first, &value);
        } else if (op == 'c') {
            ok = sm8975_pin_acknowledge(&tlmm, first);
        } else {
            abort();
        }
        printf("= %x %x\n", ok, value);
        fflush(stdout);
    }
    free(pins);
    return 0;
}
