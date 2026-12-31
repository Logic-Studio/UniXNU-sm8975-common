// Forwards every register access of the RSC kit to the simulated controller
// on the other end of the pipe.
#include <stdio.h>
#include <stdlib.h>
#include "Rsc.h"

static uint32_t number(void)
{
    uint32_t v;
    if (scanf("%x", &v) != 1) abort();
    return v;
}

static uint32_t read32(void *context, uint32_t offset)
{
    if (context != stdout) abort();
    printf("r %x\n", offset);
    fflush(stdout);
    return number();
}

static void write32(void *context, uint32_t offset, uint32_t value)
{
    if (context != stdout) abort();
    printf("w %x %x\n", offset, value);
}

static void pause_once(void *context)
{
    if (context != stdout) abort();
    puts("p");
}

static void arguments(void)
{
    struct Sm8975Rsc rsc = {0};
    const struct Sm8975Command command = {0x40a00, 1};
    const struct Sm8975RscIo good = {stdout, read32, write32, pause_once, 1};
    struct Sm8975RscIo io[4] = {good, good, good, good};
    io[0].read32 = 0;
    io[1].write32 = 0;
    io[2].pause = 0;
    io[3].polls = 0;
    for (unsigned i = 0; i < 4; ++i) if (sm8975_rsc_open(&rsc, &io[i]) != SM8975_RSC_ARGUMENT) abort();
    if (sm8975_rsc_open(0, &good) != SM8975_RSC_ARGUMENT || sm8975_rsc_open(&rsc, 0) != SM8975_RSC_ARGUMENT ||
        sm8975_rsc_vote(0, &command, 1) != SM8975_RSC_ARGUMENT ||
        sm8975_rsc_vote(&rsc, &command, 1) != SM8975_RSC_ARGUMENT) abort();
}

int main(void)
{
    arguments();
    struct Sm8975Rsc rsc = {0};
    char op;
    while (scanf(" %c", &op) == 1) {
        unsigned status;
        if (op == 'o') {
            const struct Sm8975RscIo io = {stdout, read32, write32, pause_once, number()};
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
