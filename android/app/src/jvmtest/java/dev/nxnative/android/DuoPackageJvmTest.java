package dev.nxnative.android;

import java.io.*;
import java.nio.file.Files;
import java.util.zip.*;

public final class DuoPackageJvmTest {
    private static final String TITLE = "0100000000001234";
    private static final String BUILD = "AABBCCDDEEFF0099";
    private static final String MODULE = "dualscreen/modules/android-arm64-v8a/" + TITLE + ".so";

    private static byte[] zip(String... paths) throws IOException {
        ByteArrayOutputStream data = new ByteArrayOutputStream();
        try (ZipOutputStream zip = new ZipOutputStream(data)) {
            for (String path : paths) {
                zip.putNextEntry(new ZipEntry(path));
                zip.write(new byte[]{1, 2, 3});
                zip.closeEntry();
            }
        }
        return data.toByteArray();
    }

    private static String pin(byte[] data) throws IOException {
        return TITLE + "\t1.0\t" + DuoPackage.hash(data) + "\t" + BUILD + "0102030405060708";
    }

    private static void reject(byte[] data, String title, String pin) {
        try {
            new DuoPackage(new ByteArrayInputStream(data), title, pin);
            throw new AssertionError("invalid package accepted");
        } catch (IOException expected) { }
    }

    public static void main(String[] args) throws IOException {
        byte[] zip = zip("package.json", "dualscreen/manifest.json", MODULE, "dualscreen/" + BUILD + ".json", "dualscreen/0000000000000000.json");
        String pin = pin(zip);
        DuoPackage pkg = new DuoPackage(new ByteArrayInputStream(zip), TITLE, pin);
        assert pkg.matches(BUILD.toLowerCase(java.util.Locale.ROOT) + "0102030405060708");
        assert !pkg.matches(BUILD);
        assert !pkg.matches(BUILD + "0102030405060709");
        assert !pkg.matches("00000000000000000102030405060708");
        byte[] empty = zip();
        reject(empty, TITLE, pin(empty));
        assert !pkg.matches(null) && !pkg.matches("short");
        assert pkg.module().length == 3;
        File dest = new File(args[0], "companions/game.zip");
        pkg.install(dest);
        assert java.util.Arrays.equals(zip, Files.readAllBytes(dest.toPath()));
        reject(zip, "0100000000001235", pin);
        zip[10] ^= 1;
        reject(zip, TITLE, pin);
        for (String bad : new String[]{"/absolute", "../parent", "x\\y"}) {
            byte[] data = zip("package.json", "dualscreen/manifest.json", bad);
            reject(data, TITLE, pin(data));
        }
        reject(new byte[(8 << 20) + 1], TITLE, pin);
        if (args.length == 4) {
            String profile = Files.readString(new File(args[1]).toPath()).trim();
            try (InputStream in = new FileInputStream(args[2])) {
                DuoPackage real = new DuoPackage(in, profile.split("\\t")[0], profile);
                assert real.matches(args[3]);
            }
        }
    }
}
