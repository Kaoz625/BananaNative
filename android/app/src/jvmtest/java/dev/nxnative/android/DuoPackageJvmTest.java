package dev.nxnative.android;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.zip.*;

public final class DuoPackageJvmTest {
    private static final String TITLE = "0100000000001234";
    private static final String BUILD = "AABBCCDDEEFF0099";
    private static final String FULL = BUILD + "0102030405060708";
    private static final String MODULE = "modules/android-arm64-v8a/" + TITLE + ".so";
    private static final String BASE = "\"format\":1,\"title_id\":\"" + TITLE + "\"";
    private static final String FILE = "dualscreen/" + BUILD + ".json";

    private static byte[] zip(String metadata, String... pairs) throws IOException {
        ByteArrayOutputStream data = new ByteArrayOutputStream();
        try (ZipOutputStream zip = new ZipOutputStream(data)) {
            add(zip, "package.json", "{" + BASE + ",\"type\":\"dual-screen-mod\",\"name\":\"Custom\",\"version\":\"7.2.1-beta\"" + metadata + "}");
            add(zip, "dualscreen/manifest.json", "{" + BASE + ",\"pages\":[{\"id\":\"map\",\"widgets\":[]}]" + metadata + "}");
            for (int i = 0; i < pairs.length; i += 2) add(zip, pairs[i], pairs[i+1]);
        }
        return data.toByteArray();
    }

    private static void add(ZipOutputStream out, String name, String content) throws IOException {
        out.putNextEntry(new ZipEntry(name));
        out.write(content.getBytes(StandardCharsets.UTF_8));
        out.closeEntry();
    }

    private static DuoPackage parse(byte[] bytes) throws IOException {
        return new DuoPackage(new ByteArrayInputStream(bytes), TITLE);
    }

    private static void reject(byte[] data, String title) {
        try {
            new DuoPackage(new ByteArrayInputStream(data), title);
            throw new AssertionError("invalid package accepted");
        } catch (IOException expected) { }
    }

    public static void main(String[] args) throws IOException {
        assert DuoButtons.mask("L") == 64 && DuoButtons.mask("X") == 4;
        assert DuoButtons.mask("Minus") == 2048 && DuoButtons.mask("DUp") == 8192;
        assert DuoButtons.mask("unknown") == 0;
        byte[] zip = zip("", FILE, "{}");
        DuoPackage pkg = parse(zip);
        assert pkg.version.equals("7.2.1-beta");
        assert pkg.data(FULL.toLowerCase(java.util.Locale.ROOT)) != null;
        assert pkg.data(BUILD) == null && pkg.data(null) == null;
        assert pkg.data("00000000000000000102030405060708") == null;
        assert pkg.module() == null;
        assert parse(zip("")).data(FULL).equals("{}");
        assert parse(zip("", FILE.toLowerCase(java.util.Locale.ROOT), "{\"x\":1}", "dualscreen/data.json", "{}"))
                .data(FULL).equals("{\"x\":1}");
        assert parse(zip("", "dualscreen/data.json", "{}")).data(FULL).equals("{}");
        String mod = ",\"requires_module\":true,\"module\":{\"abi\":1,\"build_ids\":[\"" + BUILD
                + "\"],\"libraries\":{\"android-arm64-v8a\":{\"path\":\"" + MODULE + "\",\"sha256\":\""
                + DuoPackage.hash(new byte[]{65}) + "\"}}}";
        String lib = "dualscreen/" + MODULE;
        DuoPackage nativePkg = parse(zip(mod, lib, "A"));
        assert nativePkg.module()[0] == 65 && nativePkg.data(FULL) != null;
        assert nativePkg.data("00000000000000000102030405060708") == null;
        reject(zip(mod, lib, "B"), TITLE);
        reject(zip(mod), TITLE);
        reject(zip("", lib, "A"), TITLE);
        reject(zip(mod.replace("\"abi\":1", "\"abi\":2"), lib, "A"), TITLE);
        reject(zip(",\"min_runtime\":\"14\""), TITLE);
        File dest = new File(args[0], "companions/game.zip");
        pkg.install(dest);
        assert java.util.Arrays.equals(zip, Files.readAllBytes(dest.toPath()));
        reject(zip, "0100000000001235");
        reject(new byte[0], TITLE);
        for (String bad : new String[]{"/absolute", "../parent", "x\\y"}) reject(zip("", bad, "{}"), TITLE);
        reject(new byte[(8 << 20) + 1], TITLE);
        if (args.length == 4) {
            try (InputStream in = new FileInputStream(args[2])) {
                assert new DuoPackage(in, args[1]).data(args[3]) != null;
            }
        }
    }
}
