// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

// Forwards every register access of a kit to the simulated device on the other
// end of the pipe.
#pragma once
#include <stdio.h>
#include <stdlib.h>
#include "Io.h"

static int cookie;

static uint32_t number(void)
{
    uint32_t v;
    if (scanf("%x", &v) != 1) abort();
    return v;
}

static uint32_t read32(void *context, uint32_t offset)
{
    if (context != &cookie) abort();
    printf("r %x\n", offset);
    fflush(stdout);
    return number();
}

static void write32(void *context, uint32_t offset, uint32_t value)
{
    if (context != &cookie) abort();
    printf("w %x %x\n", offset, value);
}

static void pause_once(void *context)
{
    if (context != &cookie) abort();
    puts("p");
}

static struct Sm8975Io bridge(uint32_t polls)
{
    return (struct Sm8975Io){&cookie, read32, write32, pause_once, polls};
}

// One missing callback or limit at a time.
static struct Sm8975Io incomplete(unsigned i)
{
    struct Sm8975Io io = bridge(1);
    if (i == 0) io.read32 = 0;
    if (i == 1) io.write32 = 0;
    if (i == 2) io.pause = 0;
    if (i == 3) io.polls = 0;
    return io;
}

static void require(bool ok) { if (!ok) abort(); }
