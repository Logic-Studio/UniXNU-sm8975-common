// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

#include "bridge.h"
#include "Rsc.h"

static void arguments(void)
{
    struct Sm8975Rsc rsc = {0};
    const struct Sm8975Command command = {0x40a00, 1};
    const struct Sm8975Io io = bridge(1);
    for (unsigned i = 0; i < 4; ++i) {
        const struct Sm8975Io bad = incomplete(i);
        require(sm8975_rsc_open(&rsc, &bad) == SM8975_RSC_ARGUMENT);
    }
    require(sm8975_rsc_open(0, &io) == SM8975_RSC_ARGUMENT && sm8975_rsc_open(&rsc, 0) == SM8975_RSC_ARGUMENT);
    require(sm8975_rsc_vote(0, &command, 1) == SM8975_RSC_ARGUMENT);
    require(sm8975_rsc_vote(&rsc, &command, 1) == SM8975_RSC_ARGUMENT);
}

int main(void)
{
    arguments();
    struct Sm8975Rsc rsc = {0};
    char op;
    while (scanf(" %c", &op) == 1) {
        unsigned status = 0;
        if (op == 'o') {
            const struct Sm8975Io io = bridge(number());
            status = sm8975_rsc_open(&rsc, &io);
        } else if (op == 'v') {
            const unsigned count = number(), given = number();
            struct Sm8975Command *commands = malloc((given + 1) * sizeof(*commands));
            for (unsigned i = 0; i < given; ++i) {
                commands[i].address = number();
                commands[i].value = number();
            }
            status = sm8975_rsc_vote(&rsc, given ? commands : 0, count);
            free(commands);
        } else {
            abort();
        }
        printf("= %x\n", status);
        fflush(stdout);
    }
    return 0;
}
