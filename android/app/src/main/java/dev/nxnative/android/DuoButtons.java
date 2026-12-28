package dev.nxnative.android;

import java.util.List;

final class DuoButtons {
    // NpadButton bit order in dm_input.h
    private static final List<String> NAMES = List.of("A", "B", "X", "Y", "LS", "RS", "L", "R",
            "ZL", "ZR", "Plus", "Minus", "DLeft", "DUp", "DRight", "DDown");

    static long mask(String key) {
        int bit = NAMES.indexOf(key);
        return bit < 0 ? 0 : 1L << bit;
    }
}
