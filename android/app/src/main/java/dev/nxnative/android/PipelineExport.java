package dev.nxnative.android;

import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.regex.Pattern;

/** Only typed draw records leave the game directory. Neither logs nor Vulkan cache files are attachments. */
final class PipelineExport {
    private static final Pattern MODULE = Pattern.compile("(main|sdk|subsdk[0-9]{1,2}|rtld)=[a-f0-9]{32}");
    private static final Pattern DRAW = Pattern.compile("draw\\t[a-f0-9]{16}\\t[a-f0-9]{16}\\t(?:[a-f0-9]{2}){42,212}\\t[0-9]{1,10}\\t[0-9]{1,10}\\t[0-9]{1,10}");
    private static final int LIMIT = 16384;

    static String name(String id) {
        if (!id.matches("[0-9A-F]{16}")) throw new IllegalArgumentException();
        return id + "-pipelines.txt";
    }

    private static boolean header(String line, String id) {
        if (!line.startsWith("BNP1\t" + id + "\t3710792d\t")) return false;
        String[] parts = line.split("\t", -1);
        boolean main = false;
        for (int i = 3; i < parts.length; i++) {
            if (!MODULE.matcher(parts[i]).matches()) return false;
            if (parts[i].startsWith("main=")) main = true;
        }
        return main;
    }

    // For repeated observations retain the largest wait, with its own frame and build time.
    static int write(File dir, String id, File out) throws IOException {
        name(id);
        Map<String, Map<String, String>> builds = new LinkedHashMap<>();
        int count = 0;
        for (String file : new String[]{"pipeline-draws.tsv", "pipeline-draws.tsv.prev"}) {
            File journal = new File(dir, file);
            if (!journal.isFile()) continue;
            try (BufferedReader in = Files.newBufferedReader(journal.toPath(), StandardCharsets.US_ASCII)) {
                Map<String, String> rows = null;
                for (String line; (line = in.readLine()) != null;) {
                    if (line.startsWith("BNP1")) {
                        rows = header(line, id) ? builds.computeIfAbsent(line, key -> new LinkedHashMap<>()) : null;
                    } else if (rows != null && line.length() <= 512 && DRAW.matcher(line).matches()) {
                        String[] cols = line.split("\t");
                        String key = cols[1] + cols[2] + cols[3];
                        String old = rows.get(key);
                        if (old == null) {
                            if (count >= LIMIT) continue;
                            count++;
                        } else if (Long.parseLong(cols[6]) <= Long.parseLong(old.substring(old.lastIndexOf('\t') + 1))) continue;
                        rows.put(key, line);
                    }
                }
            }
        }
        if (count == 0) return 0;
        try (BufferedWriter writer = Files.newBufferedWriter(out.toPath(), StandardCharsets.US_ASCII)) {
            writer.write("# Banana Native pipelines v1\n# draw: vertex pixel state first_frame build_us wait_us\n");
            for (Map.Entry<String, Map<String, String>> build : builds.entrySet()) {
                if (build.getValue().isEmpty()) continue;
                writer.write(build.getKey());
                writer.newLine();
                for (String row : build.getValue().values()) {
                    writer.write(row);
                    writer.newLine();
                }
            }
        }
        return count;
    }
}
