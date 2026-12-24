package dev.nxnative.android;

import static dev.nxnative.android.SecondScreenPolicy.*;

public final class SecondScreenPolicyJvmTest {
    public static void main(String[] args) {
        assert parse("") == OFF && parse("0") == OFF && parse("4") == OFF;
        assert parse("1") == BUILT_IN && parse("2") == ANY && parse("3") == AUTO;
        for (boolean game : new boolean[]{true, false}) {
            for (boolean other : new boolean[]{true, false}) {
                assert !eligible(OFF, game, other);
                assert eligible(ANY, game, other);
                assert eligible(BUILT_IN, game, other) == (game && other);
                assert eligible(AUTO, game, other) == (game && other);
            }
        }
        long threshold = 512L << 20;
        assert !pressure(false, 2 * threshold + 1, threshold);
        assert pressure(false, 2 * threshold, threshold);
        assert pressure(false, threshold, threshold);
        assert !pressure(false, 0, 0);
        assert pressure(true, 3 * threshold, threshold);
    }
}
