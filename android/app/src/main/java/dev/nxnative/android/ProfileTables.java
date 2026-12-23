package dev.nxnative.android;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.ByteArrayInputStream;
import java.io.DataInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;

/** Restore exact TSV bytes before the packer checks profile hashes. See tools/compact_profiles.py. */
final class ProfileTables {
    private static final byte[] HEX = "0123456789abcdef".getBytes(StandardCharsets.US_ASCII);

    private static void key(DataInputStream in, OutputStream out) throws IOException {
        for (int i = 0; i < 8; i++) {
            int b = in.readUnsignedByte();
            out.write(HEX[b >> 4]);
            out.write(HEX[b & 15]);
        }
    }

    private static int length(DataInputStream in) throws IOException {
        int n = in.readInt();
        if (n < 0 || n > 1 << 20) throw new IOException("Invalid profile field length");
        return n;
    }

    // Retain just the current game's packed keys across consecutive ZIP entries.
    private String folder;
    private long[] keys = new long[0];

    private void writeKey(OutputStream out, int index) throws IOException {
        if (index < 0 || index >= keys.length) throw new IOException("Invalid shader key index");
        long key = keys[index] ^ Long.MIN_VALUE;
        for (int shift = 60; shift >= 0; shift -= 4) out.write(HEX[(int)(key >>> shift) & 15]);
    }

    private static long delta(DataInputStream in) throws IOException {
        long value = 0;
        for (int shift = 0; shift <= 56; shift += 7) {
            int b = in.readUnsignedByte();
            value |= (long)(b & 127) << shift;
            if (b < 128) return (value >>> 1) ^ -(value & 1);
        }
        throw new IOException("Invalid profile delta");
    }

    private static void source(DataInputStream in, OutputStream out, byte[] template, long[] numbers) throws IOException {
        if (template == null) throw new IOException("Missing profile source");
        int start = 0, field = 0;
        for (int i = 0; i < template.length; i++) {
            if (template[i] != 0) continue;
            out.write(template, start, i - start);
            start = i + 1;
            int width = in.readUnsignedByte();
            boolean hex = width >= 32;
            if (hex) { out.write('0'); out.write('x'); width -= 34; }
            if (field >= numbers.length || width < 1 || width > 14) throw new IOException("Invalid profile number");
            long value = numbers[field] += delta(in);
            field++;
            String digits = Long.toString(value, hex ? 16 : 10);
            if (value < 0 || digits.length() > width) throw new IOException("Invalid profile digits");
            for (int j = digits.length(); j < width; j++) out.write('0');
            out.write(digits.getBytes(StandardCharsets.US_ASCII));
        }
        out.write(template, start, template.length - start);
        Arrays.fill(numbers, field, numbers.length, 0);
    }

    private static final class Label {
        final byte[] pkg, stage;
        int next;
        Label(DataInputStream in) throws IOException {
            pkg = new byte[length(in)];
            stage = new byte[length(in)];
            in.readFully(pkg);
            in.readFully(stage);
        }
    }

    // One ZIP entry per call. Leave the caller's archive and destination open.
    void restore(String name, InputStream input, OutputStream output) throws IOException {
        DataInputStream in = new DataInputStream(new BufferedInputStream(input, 65536));
        OutputStream out = new BufferedOutputStream(output, 65536);
        if (in.readInt() != 0x424e5432) throw new IOException("Invalid profile table header");
        String parent = name.substring(0, name.lastIndexOf('/') + 1);
        boolean map = name.endsWith("/shader_map.tsv.bnt");
        int count = length(in), next = 0, vertex = 0, pixel = 0;
        if (!map && count != 0) throw new IOException("Unexpected pair dictionary");
        if (map || !parent.equals(folder)) {
            folder = parent;
            // Flip the sign bit so Arrays.sort matches unsigned hexadecimal order.
            keys = new long[count];
            for (int i = 0; i < count; i++) keys[i] = in.readLong() ^ Long.MIN_VALUE;
        }
        int size = in.readInt();
        if (size < 0 || size > (32 << 20)) throw new IOException("Invalid profile number stream");
        byte[] data = new byte[size];
        in.readFully(data);
        DataInputStream values = new DataInputStream(new ByteArrayInputStream(data));
        ArrayList<Label> labels = new ArrayList<>();
        byte[] template = null;
        long[] numbers = new long[255];
        for (;;) {
            int tag = in.readUnsignedByte();
            switch (tag) {
                case 7:
                case 0:
                    if (tag == 7) writeKey(out, vertex += delta(in));
                    byte[] line = new byte[length(in)];
                    in.readFully(line);
                    out.write(line);
                    break;
                case 1:
                    key(in, out);
                    out.write('\t');
                    key(in, out);
                    out.write('\n');
                    break;
                case 2:
                    labels.add(new Label(in));
                    break;
                case 5:
                    template = new byte[length(in)];
                    in.readFully(template);
                    break;
                case 6:
                case 3:
                    long id = delta(values);
                    if (!map || id < 0 || id >= labels.size()) throw new IOException("Missing profile package");
                    Label label = labels.get((int)id);
                    label.next += delta(values);
                    out.write(label.pkg);
                    out.write('\t');
                    out.write(Integer.toString(label.next++).getBytes(StandardCharsets.US_ASCII));
                    out.write('\t');
                    out.write(label.stage);
                    out.write('\t');
                    writeKey(out, next++);
                    out.write('\t');
                    if (tag == 3) source(values, out, template, numbers);
                    else {
                        byte[] raw = new byte[length(in)];
                        in.readFully(raw);
                        out.write(raw);
                    }
                    out.write('\n');
                    break;
                case 4:
                    if (map) throw new IOException("Unexpected pair in shader map");
                    writeKey(out, vertex += delta(in));
                    out.write('\t');
                    writeKey(out, pixel += delta(in));
                    out.write('\n');
                    break;
                case 255:
                    if (values.read() != -1) throw new IOException("Unused profile numbers");
                    if (next != count) throw new IOException("Unused shader keys");
                    if (in.read() != -1) throw new IOException("Trailing profile data");
                    if (map) Arrays.sort(keys);
                    out.flush();
                    return;
                default:
                    throw new IOException("Unknown profile record");
            }
        }
    }
}
