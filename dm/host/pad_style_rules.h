// DM_PAD_STYLE (Android): the style each controller is shown in (dm_pad_style), by player or by input device name. No input state: android/input_android.c applies it
#pragma once
#include <stddef.h>
#include <string.h>
#include "dm_input.h"

enum { PAD_STYLE_RULES = 8, PAD_STYLE_NAME = 64 };
// player: 0-based; -1 with no device: every controller
typedef struct { int player; char device[PAD_STYLE_NAME]; dm_pad_style_kind style; } pad_style_rule;
typedef struct { int n; pad_style_rule rule[PAD_STYLE_RULES]; } pad_style_rules;

static inline int pad_style_kind_parse(const char *s, size_t n, dm_pad_style_kind *out) {
    static const struct { const char *name; dm_pad_style_kind kind; } kinds[] = {
        {"auto", DM_PAD_STYLE_AUTO}, {"pro", DM_PAD_STYLE_PRO}, {"dual", DM_PAD_STYLE_DUAL}, {"left", DM_PAD_STYLE_LEFT}, {"right", DM_PAD_STYLE_RIGHT},
    };
    for (size_t i = 0; i < sizeof kinds / sizeof kinds[0]; i++)
        if (strlen(kinds[i].name) == n && !strncmp(s, kinds[i].name, n)) { *out = kinds[i].kind; return 1; }
    return 0;
}
static inline int pad_style_all_digits(const char *s, size_t n) {
    for (size_t i = 0; i < n; i++) if (s[i] < '0' || s[i] > '9') return 0;
    return n > 0;
}
// One entry, n characters: "<style>" for every controller, or "<player>=<style>" (1..players) / "<device name>=<style>". 0 when it is none of these
static inline int pad_style_rule_parse(const char *entry, size_t n, int players, pad_style_rule *r) {
    memset(r, 0, sizeof *r);
    r->player = -1;
    const char *eq = memchr(entry, '=', n);
    if (!eq) return pad_style_kind_parse(entry, n, &r->style);
    size_t who = (size_t)(eq - entry);
    if (!pad_style_kind_parse(eq + 1, n - who - 1, &r->style) || !who || who >= PAD_STYLE_NAME) return 0;
    if (!pad_style_all_digits(entry, who)) { memcpy(r->device, entry, who); return 1; }
    int player = 0;
    for (size_t i = 0; i < who && player <= players; i++) player = player * 10 + (entry[i] - '0');
    if (player < 1 || player > players) return 0;
    r->player = player - 1;
    return 1;
}
// Returns 0 and leaves r empty on bad input
static inline int pad_style_rules_parse(const char *s, int players, pad_style_rules *r) {
    memset(r, 0, sizeof *r);
    if (!s) return 1;
    size_t len = strlen(s);
    if (len && s[len - 1] == ',') return 0;
    pad_style_rules parsed = {0};
    for (const char *entry = s; *entry;) {
        const char *comma = strchr(entry, ',');
        size_t n = comma ? (size_t)(comma - entry) : strlen(entry);
        if (parsed.n == PAD_STYLE_RULES || !pad_style_rule_parse(entry, n, players, &parsed.rule[parsed.n])) return 0;
        parsed.n++;
        entry += n + (comma != NULL);
    }
    *r = parsed;
    return 1;
}
// A rule naming the device wins over one naming the player, which wins over one for every controller; the first of each
static inline dm_pad_style_kind pad_style_for(const pad_style_rules *r, int player, const char *device) {
    const pad_style_rule *by_player = NULL, *by_all = NULL;
    for (int i = 0; i < r->n; i++) {
        const pad_style_rule *rule = &r->rule[i];
        if (rule->device[0]) { if (device && !strcmp(rule->device, device)) return rule->style; }
        else if (rule->player == player) { if (!by_player) by_player = rule; }
        else if (rule->player < 0 && !by_all) by_all = rule;
    }
    return by_player ? by_player->style : by_all ? by_all->style : DM_PAD_STYLE_AUTO;
}
