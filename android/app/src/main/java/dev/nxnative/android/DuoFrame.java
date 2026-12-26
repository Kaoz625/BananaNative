package dev.nxnative.android;

import android.graphics.Bitmap;
import android.graphics.Rect;
import android.os.Handler;
import android.view.PixelCopy;
import android.view.Surface;

/** Only the game's own Surface, with the same centred 16:9 viewport as the presenter.
 * All visible game_view widgets share one capture. Never copy into the bitmap being drawn. */
final class DuoFrame {
    private static volatile Source current;
    private static final class Source {
        final Surface surface;
        final Rect game;
        Source(Surface surface, int width, int height) {
            this.surface = surface;
            int w = Math.min(width, height * 16 / 9), h = Math.min(height, width * 9 / 16);
            int x = (width - w) / 2, y = (height - h) / 2;
            game = new Rect(x, y, x + w, y + h);
        }
    }

    static void source(Surface surface, int width, int height) {
        current = new Source(surface, width, height);
    }
    static void detach(Surface surface) {
        Source src = current;
        if (src != null && src.surface == surface) current = null;
    }

    private final Handler worker;
    private final Runnable changed;
    private Bitmap front, back;
    private long next;
    private boolean pending;

    DuoFrame(Handler worker, Runnable changed) {
        this.worker = worker;
        this.changed = changed;
    }

    Bitmap bitmap() { return front; }

    void request(long now) {
        Source src = current;
        if (pending || now < next || src == null || !src.surface.isValid() || src.game.isEmpty()) return;
        next = now + 100;
        if (back == null) back = Bitmap.createBitmap(1280, 720, Bitmap.Config.ARGB_8888);
        pending = true;
        try {
            PixelCopy.request(src.surface, new Rect(src.game), back, result -> {
                pending = false;
                if (result != PixelCopy.SUCCESS || current != src) return;
                Bitmap old = front;
                front = back;
                back = old;
                changed.run();
            }, worker);
        } catch (IllegalArgumentException e) {
            pending = false; // The source can disappear between isValid and request.
            if (src == current && src.surface.isValid()) throw e;
        }
    }
}
