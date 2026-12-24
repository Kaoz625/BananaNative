package dev.nxnative.android;

/** Values stored in DM_SECOND_SCREEN. Only an explicit Any display may take an external screen. */
final class SecondScreenPolicy {
    static final int OFF = 0, BUILT_IN = 1, ANY = 2, AUTO = 3;

    static int parse(String value) {
        switch (value) {
            case "1": return BUILT_IN;
            case "2": return ANY;
            case "3": return AUTO;
            default: return OFF;
        }
    }

    static boolean eligible(int mode, boolean gameInternal, boolean otherInternal) {
        return mode == ANY || (mode == BUILT_IN || mode == AUTO) && gameInternal && otherInternal;
    }

    // Leave one extra low-memory threshold for allocations between samples and starting the activity.
    static boolean pressure(boolean low, long available, long threshold) {
        return low || threshold > 0 && available <= 2 * threshold;
    }
}
