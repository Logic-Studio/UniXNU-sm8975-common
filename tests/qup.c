// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

#include "bridge.h"
#include "Qup.h"

static void arguments(void)
{
    struct Sm8975Qup4 qup = {0};
    struct Sm8975QupRate rate;
    const struct Sm8975Io io = bridge(1);
    for (unsigned closed = 0; closed < 5; ++closed) {
        const struct Sm8975Io bad = incomplete(closed);
        // A failed open must also close an open instance.
        require(sm8975_qup4_open(&qup, &io) && !sm8975_qup4_open(&qup, closed < 4 ? &bad : 0));
        require(!sm8975_qup4_on(&qup, 0) && !sm8975_qup4_off(&qup, 0) &&
                !sm8975_qup4_rate(&qup, 0, 1, 1, 1, &rate));
    }
    require(!sm8975_qup4_open(0, &io) && !sm8975_qup4_on(0, 0) && !sm8975_qup4_off(0, 0) &&
            !sm8975_qup4_rate(0, 0, 1, 1, 1, &rate));
    require(sm8975_qup4_open(&qup, &io) && !sm8975_qup4_rate(&qup, 0, 1, 1, 1, 0));
}

int main(void)
{
    arguments();
    struct Sm8975Qup4 qup = {0};
    char op;
    while (scanf(" %c", &op) == 1) {
        const uint32_t first = number();
        if (op == 'o') {
            const struct Sm8975Io io = bridge(first);
            printf("= %x\n", sm8975_qup4_open(&qup, &io));
        } else if (op == '+') {
            printf("= %x\n", sm8975_qup4_on(&qup, first));
        } else if (op == '-') {
            printf("= %x\n", sm8975_qup4_off(&qup, first));
        } else if (op == 'f') {
            const uint32_t serial = number(), ceiling = number(), oversampling = number();
            struct Sm8975QupRate rate = {0xa5, 0xa5, 0xa5};
            const bool ok = sm8975_qup4_rate(&qup, first, serial, ceiling, oversampling, &rate);
            require(ok || (rate.level == 0xa5 && rate.source_hz == 0xa5 && rate.serial_hz == 0xa5));
            if (ok) printf("= 1 %x %x %x\n", rate.level, rate.source_hz, rate.serial_hz);
            else puts("= 0");
        } else {
            abort();
        }
        fflush(stdout);
    }
    return 0;
}
