// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2027, JohnsonGee

// Replays binary cases from stdin. Each database lives in an exact-size
// allocation so the address sanitizer catches any read past its end.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "Rpmh.h"

static void need(void *p, size_t n) { if (n && fread(p, 1, n, stdin) != n) abort(); }
static uint32_t word(void) { uint32_t v; need(&v, 4); return v; }

static void commands(unsigned n, const struct Sm8975Command *c)
{
    // A refused request must leave the caller's buffer alone.
    for (unsigned i = n; i < SM8975_VRM_COMMANDS; ++i)
        if (c[i].address != 0xa5a5a5a5 || c[i].value != 0xa5a5a5a5) abort();
    printf("%u", n);
    for (unsigned i = 0; i < n; ++i) printf(" %x:%x", c[i].address, c[i].value);
    putchar('\n');
}

int main(void)
{
    int op;
    while ((op = getchar()) != EOF) {
        struct Sm8975Command out[SM8975_VRM_COMMANDS];
        memset(out, 0xa5, sizeof(out));
        if (op == 'f') {
            const uint32_t bytes = word(), length = word();
            uint8_t *db = malloc(bytes ? bytes : 1);
            char *name = malloc(length + 1);
            need(db, bytes);
            need(name, length);
            name[length] = 0;
            struct Sm8975Resource r, before;
            memset(&r, 0xa5, sizeof(r));
            memcpy(&before, &r, sizeof(r));
            const unsigned status = sm8975_cmd_db_find(db, bytes, name, &r);
            if (status && memcmp(&before, &r, sizeof(r))) abort();
            printf("%u", status);
            if (!status) {
                printf(" %x %u %u", r.address, r.kind, r.level_count);
                for (unsigned i = 0; i < SM8975_ARC_LEVELS; ++i)
                    if (i < r.level_count) printf(" %u", r.levels[i]);
                    else if (r.levels[i]) abort();
            }
            putchar('\n');
            free(db);
            free(name);
            continue;
        }
        struct Sm8975Resource r = {0};
        r.address = word();
        r.kind = (uint8_t)word();
        r.level_count = (uint8_t)word();
        for (unsigned i = 0; i < SM8975_ARC_LEVELS; ++i) r.levels[i] = (uint16_t)word();
        if (op == 'v') {
            struct Sm8975Rail rail;
            rail.min_uv = word();
            rail.max_uv = word();
            rail.regulator = (enum Sm8975Regulator)word();
            const uint32_t uv = word(), mode = word();
            commands(sm8975_vrm_on(&r, &rail, uv, (enum Sm8975Mode)mode, out), out);
        } else if (op == 'o') {
            commands(sm8975_vrm_off(&r, out), out);
        } else if (op == 'a') {
            const uint32_t low = word(), high = word(), level = word();
            commands(sm8975_arc_vote(&r, low, high, level, out), out);
        } else if (op == 'b') {
            const uint32_t average = word(), peak = word();
            commands(sm8975_bcm_vote(&r, average, peak, out), out);
        } else {
            abort();
        }
    }
    struct Sm8975Resource r = {0};
    struct Sm8975Rail rail = {0};
    struct Sm8975Command out;
    const uint8_t db[1] = {0};
    if (sm8975_cmd_db_find(0, 0, "a", &r) != SM8975_DB_ARGUMENT ||
        sm8975_cmd_db_find(db, 1, 0, &r) != SM8975_DB_ARGUMENT ||
        sm8975_cmd_db_find(db, 1, "a", 0) != SM8975_DB_ARGUMENT ||
        sm8975_vrm_on(0, &rail, 1000, SM8975_MODE_NONE, &out) ||
        sm8975_vrm_on(&r, 0, 1000, SM8975_MODE_NONE, &out) || sm8975_vrm_on(&r, &rail, 1000, SM8975_MODE_NONE, 0) ||
        sm8975_bcm_vote(0, 1, 1, &out) || sm8975_bcm_vote(&r, 1, 1, 0) || sm8975_vrm_off(0, &out) || sm8975_vrm_off(&r, 0) ||
        sm8975_arc_vote(0, 0, 0, 0, &out) || sm8975_arc_vote(&r, 0, 0, 0, 0)) abort();
    return ferror(stdout) || fflush(stdout);
}
