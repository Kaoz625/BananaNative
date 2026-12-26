package dev.nxnative.android;

import java.io.*;
import java.security.*;
import java.util.*;
import java.util.zip.*;

/** The signed APK pins whole upstream archives, including their manifests and build tables.
 * A checksum supplied by an add-on alone cannot authorize code execution. No ZIP paths reach disk. */
final class DuoPackage {
    final Map<String, byte[]> entries = new HashMap<>();
    final byte[] archive;
    final String version;
    final String title;
    private final Set<String> builds;

    static String hash(byte[] bytes) throws IOException {
        try {
            StringBuilder s = new StringBuilder();
            for (byte b : MessageDigest.getInstance("SHA-256").digest(bytes))
                s.append(Integer.toHexString(256 + (b & 255)).substring(1));
            return s.toString();
        } catch (NoSuchAlgorithmException e) { throw new IOException(e); }
    }

    private static byte[] read(InputStream in, int limit) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[16384];
        for (int n; (n = in.read(buf)) != -1;) {
            if (n > limit - out.size()) throw new IOException();
            out.write(buf, 0, n);
        }
        return out.toByteArray();
    }

    DuoPackage(InputStream in, String id, String profile) throws IOException {
        String[] fields = profile.split("\t");
        if (fields.length != 4 || !fields[0].equals(id)) throw new IOException();
        title = id;
        version = fields[1];
        builds = new HashSet<>(Arrays.asList(fields[3].split(",")));
        archive = read(in, 8 << 20);
        if (!hash(archive).equals(fields[2])) throw new IOException();
        try (ZipInputStream zip = new ZipInputStream(new ByteArrayInputStream(archive))) {
            int remaining = 32 << 20;
            for (ZipEntry e; (e = zip.getNextEntry()) != null;) {
                String path = e.getName();
                if (path.startsWith("/") || path.contains("..") || path.contains("\\")
                        || entries.containsKey(path) || entries.size() >= 64) throw new IOException();
                byte[] data = read(zip, remaining);
                entries.put(path, data);
                remaining -= data.length;
            }
        }
        if (!entries.containsKey("package.json") || !entries.containsKey("dualscreen/manifest.json")) throw new IOException();
    }

    byte[] module() { return entries.get("dualscreen/modules/android-arm64-v8a/" + title + ".so"); }

    boolean matches(String build) {
        if (build == null || build.length() != 32 || !builds.contains(build.toUpperCase(Locale.ROOT))) return false;
        String key = build.substring(0, 16).toUpperCase(Locale.ROOT);
        return entries.containsKey("dualscreen/" + key + ".json");
    }

    void install(File file) throws IOException {
        File dir = file.getParentFile();
        if (!dir.isDirectory() && !dir.mkdirs() && !dir.isDirectory()) throw new IOException();
        File tmp = File.createTempFile("duo", ".part", dir);
        try {
            try (FileOutputStream stream = new FileOutputStream(tmp)) { stream.write(archive); }
            if (!tmp.renameTo(file)) throw new IOException();
        } finally { tmp.delete(); }
    }
}
