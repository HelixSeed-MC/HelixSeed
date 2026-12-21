package GPULootSeedFinder;

import GPULootSeedFinder.loot12111.ModernStarts;
import GPULootSeedFinder.loot12111.VillageStart263;
import GPULootSeedFinder.loot12111.RuinedPortal263;

import com.google.gson.JsonParser;
import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.concurrent.TimeUnit;

final class VanillaLoot263 implements AutoCloseable {
    final String version;
    private final String digits;

    VanillaLoot263(String version) {
        this.version = version;
        digits = version.replace(".", "");
    }

    record Chest(String table, int x, int y, int z, String slots) {}
    private record Location(long seed, String structure, int chunkX, int chunkZ) {}
    // The desktop worker may receive multiple filters for the same world.
    // Only keep immutable, fully inspected inventories, never a filter verdict.
    private final LinkedHashMap<Location, Result> inventories = new LinkedHashMap<>(128, 0.75f, true);
    record Result(String structure, List<Chest> chests) {
        boolean generated() { return !structure.equals("-"); }
    }

    private static final java.util.Set<String> SOURCES = java.util.Set.of(
        "ruined_portal", "ruined_portal_nether", "buried_treasure", "desert_pyramid", "shipwreck", "village_weaponsmith"
    );

    private Process process;
    private BufferedReader reader;
    private BufferedWriter writer;
    private Path directory;

    Result inspect(String structure, long seed, int x, int z) throws IOException {
        if (!SOURCES.contains(structure)) {
            throw new IllegalArgumentException("Unsupported " + version + " loot source " + structure);
        }
        var key = new Location(seed, structure, x >> 4, z >> 4);
        Result previous = inventories.get(key);
        if (previous != null) return previous;
        Result result = decode(request(structure, seed, x, z));
        if (inventories.size() >= 4096) inventories.remove(inventories.keySet().iterator().next());
        inventories.put(key, result);
        return result;
    }

    boolean matchesStronghold(long seed, int x, int z, String settings) throws IOException {
        var groups = new java.util.HashMap<String, java.util.List<String>>();
        for (String group : settings.split(";")) {
            String[] pair = group.split("=", 2);
            if (pair.length != 2 || !(pair[0].equals("eyes") || pair[0].equals("libraries")))
                throw new IllegalArgumentException("Invalid stronghold settings");
            groups.put(pair[0], java.util.List.of(pair[1].split(",")));
        }
        String source = groups.containsKey("eyes") ? "stronghold_eyes" : "stronghold_libraries";
        String result = request(source, seed, x, z);
        if (result.equals("-")) return false;
        String[] counts = result.split(" ");
        return (!groups.containsKey("libraries") || groups.get("libraries").contains(counts[0]))
            && (!groups.containsKey("eyes") || groups.get("eyes").contains(counts[1]));
    }

    String villagePieces(long seed, int x, int z) throws IOException {
        return request("village_settings", seed, x, z);
    }

    String structurePoint(String structure, long seed, int x, int z) throws IOException {
        if (structure.equals("village")) return VillageStart263.townCenter(seed, x >> 4, z >> 4, version);
        if (structure.equals("ruined_portal") || structure.equals("ruined_portal_nether")) {
            return RuinedPortal263.chestPoint(seed, x >> 4, z >> 4, structure.endsWith("_nether"), version, false);
        }
        return request("point_" + structure, seed, x, z);
    }

    String coverPoint(String structure, long seed, int x, int z) throws IOException {
        if (structure.equals("village")) {
            // The town center is the first free block above WORLD_SURFACE_WG.
            String point = structurePoint(structure, seed, x, z);
            return point.equals("-") ? point : point + " surface";
        }
        if (structure.equals("ruined_portal") || structure.equals("ruined_portal_nether")) {
            return RuinedPortal263.chestPoint(seed, x >> 4, z >> 4, structure.endsWith("_nether"), version, true);
        }
        return request("cover_" + structure, seed, x, z);
    }

    String structureType(String structure, long seed, int x, int z) throws IOException {
        String id;
        String prefix = "";
        if (structure.equals("village")) {
            id = VillageStart263.variant(seed, x >> 4, z >> 4, version);
            if (!id.equals("-") && VillageStart263.abandoned(seed, x >> 4, z >> 4, id)) prefix = "Abandoned ";
        } else if (structure.equals("ruined_portal")) {
            id = RuinedPortal263.generate(seed, x >> 4, z >> 4, false, version)
                .map(portal -> portal.variant().id).orElse("-");
        } else {
            id = request("type_" + structure, seed, x, z).split("\t", 2)[0];
        }
        return switch (id) {
            case "fortress" -> "Fortress";
            case "bastion_remnant" -> "Bastion remnant";
            case "mineshaft_mesa" -> "Badlands";
            case "ruined_portal", "mineshaft" -> "Standard";
            case "shipwreck" -> "Ocean";
            case "shipwreck_beached" -> "Beached";
            default -> {
                String label = id.replaceFirst("^(village|ruined_portal|ocean_ruin|abandoned_camp)_", "");
                yield label.equals(id) || label.isEmpty() ? "" : prefix + Character.toUpperCase(label.charAt(0)) + label.substring(1).replace('_', ' ');
            }
        };
    }

    // A generation-only query must not depend on the presence of containers.
    // Send an entire ordered batch to the game worker rather than opening a
    // level for every candidate. Positions in the protocol are block positions.
    String starts(String structure, String[] parts, int offset, int count) throws IOException {
        char[] result = ModernStarts.batch(version, structure, parts, offset, count);
        String set = switch (structure) {
            case "abandoned_camp" -> "abandoned_camp";
            case "ancient_city" -> "ancient_cities";
            case "buried_treasure" -> "buried_treasures";
            case "desert_pyramid" -> "desert_pyramids";
            case "end_city" -> "end_cities";
            case "igloo" -> "igloos";
            case "jungle_temple" -> "jungle_temples";
            case "mineshaft" -> "mineshafts";
            case "nether_complex", "bastion_remnant", "fortress" -> "nether_complexes";
            case "nether_fossil" -> "nether_fossils";
            case "ocean_monument" -> "ocean_monuments";
            case "ocean_ruin" -> "ocean_ruins";
            case "pillager_outpost" -> "pillager_outposts";
            case "shipwreck" -> "shipwrecks";
            case "swamp_hut" -> "swamp_huts";
            case "trail_ruin" -> "trail_ruins";
            case "trial_chambers" -> "trial_chambers";
            case "woodland_mansion" -> "woodland_mansions";
            default -> throw new IllegalArgumentException("Unsupported " + version + " structure " + structure);
        };
        var message = new StringBuilder("STARTS\t").append(set).append('\t').append(structure);
        int pending = 0;
        for (int i = 0; i < count; i++, offset += 5) {
            if (result != null && result[i] != '?') continue;
            pending++;
            message.append('\t').append(parts[offset + 1]).append('\t').append(parts[offset + 2])
                   .append('\t').append(parts[offset + 3]);
        }
        String bits = pending == 0 ? "" : exchange(message.toString());
        if (bits.length() != pending) throw new IOException("Wrong number of generation results for " + structure);
        if (result == null) return bits;
        for (int i = 0, next = 0; i < result.length; i++)
            if (result[i] == '?') result[i] = bits.charAt(next++);
        return new String(result);
    }

    String spawn(String[] parts) throws IOException {
        return request("world_spawn", Long.parseLong(parts[2]), Integer.parseInt(parts[3]), Integer.parseInt(parts[4]));
    }

    String rings(String[] parts) throws IOException {
        int x = Integer.parseInt(parts[2]), z = Integer.parseInt(parts[3]);
        int radius = Integer.parseInt(parts[4]);
        var result = new StringBuilder().append(parts.length - 5);
        var message = new StringBuilder("RINGS");
        int pending = 0;
        // Both normal presets use 128 strongholds, distance 32 and initial spread 3.
        // Generate the same sequence as ChunkGeneratorStructureState. Each position
        // consumes a fork, even when it cannot move into the requested area.
        double outer = Math.hypot(x, z) + radius + 180.0;
        for (int row = 0; row < parts.length - 5; row++) {
            long seed = Long.parseLong(parts[5 + row]);
            var random = new java.util.Random(seed);
            double angle = random.nextDouble() * Math.PI * 2.0;
            int spread = 3, ring = 0, index = 0;
            for (int i = 0; i < 128; i++) {
                int center = 128 + ring * 192;
                if ((center - 40) * 16 > outer) break;
                double distance = center + (random.nextDouble() - 0.5) * 80;
                int bx = (int)Math.round(Math.cos(angle) * distance) * 16;
                int bz = (int)Math.round(Math.sin(angle) * distance) * 16;
                long fork = random.nextLong();
                // The biome search may move a start by seven chunks on either axis.
                if (Math.abs((long)bx - x) <= radius + 112L && Math.abs((long)bz - z) <= radius + 112L) {
                    message.append('\t').append(row).append('\t').append(seed).append('\t').append(bx)
                           .append('\t').append(bz).append('\t').append(fork);
                    if (++pending == 256) {
                        result.append(' ').append(exchange(message.toString()));
                        message.setLength(5);
                        pending = 0;
                    }
                }
                angle += Math.PI * 2 / spread;
                if (++index == spread) {
                    ring++;
                    index = 0;
                    spread = Math.min(spread + 2 * spread / (ring + 1), 128 - i);
                    angle += random.nextDouble() * Math.PI * 2.0;
                }
            }
        }
        if (pending > 0) result.append(' ').append(exchange(message.toString()));
        return result.toString();
    }

    private String request(String structure, long seed, int x, int z) throws IOException {
        return exchange(seed + "\t" + structure + "\t" + x + "\t" + z);
    }

    private String exchange(String message) throws IOException {
        if (process == null || !process.isAlive()) {
            close();
            start();
        }
        writer.write(message + "\n");
        writer.flush();

        for (String line; (line = reader.readLine()) != null;) {
            if (line.startsWith("HELIX_ERROR\t")) {
                throw new IOException(line.substring("HELIX_ERROR\t".length()));
            }
            if (line.startsWith("HELIX\t")) {
                return line.substring("HELIX\t".length());
            }
        }
        throw new IOException(version + " world generator exited. " + tailOfLog());
    }

    private static Result decode(String response) {
        String[] fields = response.split("\t", -1);
        List<Chest> chests = new ArrayList<>();
        if (!fields[1].isEmpty()) {
            for (String chest : fields[1].split("\\|")) {
                String[] data = chest.split("@", -1);
                String[] pos = data[1].split(",");
                chests.add(new Chest(data[0], Integer.parseInt(pos[0]), Integer.parseInt(pos[1]),
                                     Integer.parseInt(pos[2]), data[2]));
            }
        }
        return new Result(fields[0], List.copyOf(chests));
    }

    private String tailOfLog() throws IOException {
        try (var lines = Files.lines(directory.resolve("generator.log"), StandardCharsets.UTF_8)) {
            return lines.reduce("", (last, line) -> line.isBlank() ? last : line);
        }
    }

    private void start() throws IOException {
        String java = System.getenv("HELIXSEED_JAVA25");
        if (java == null || java.isBlank()) {
            String executable = System.getProperty("os.name").startsWith("Windows") ? "java.exe" : "java";
            java = Runtime.version().feature() >= 25
                ? Path.of(System.getProperty("java.home"), "bin", executable).toString() : executable;
        }

        String classpath = minecraftClasspath();
        directory = Files.createTempDirectory("helixseed-" + version + "-");
        Path source = directory.resolve("VanillaChest" + digits + ".java");
        try {
            // The older API has different constructor and sampler signatures.
            // Keep a single source for the shared server and adapt those calls.
            String api = (digits.equals("264") || digits.equals("2641")) ? "264" : "263";
            try (var resource = VanillaLoot263.class.getResourceAsStream("/VanillaChest" + api + ".java")) {
                if (resource == null) throw new IOException("Missing bundled " + version + " loot generator");
                if (api.equals(digits)) Files.copy(resource,source);
                else if (api.equals("264")) {
                    String text = new String(resource.readAllBytes(), StandardCharsets.UTF_8)
                            .replace("VanillaChest264", "VanillaChest" + digits)
                            .replace("26.4", version);
                    Files.writeString(source, text);
                }
                else {
                    String text = new String(resource.readAllBytes(),StandardCharsets.UTF_8)
                        .replace("com.mojang.authlib.services","com.mojang.authlib.yggdrasil")
                        .replace("datapackWorldRegistries()", "datapackWorldgen()")
                        .replace("RandomState.create(noises, seed, generator.generatorSettings().value())",
                                 "RandomState.create(generator.generatorSettings().value(), noises, seed)")
                        .replace("getStructureTemplateManager()", "getStructureManager()")
                        .replace("createForFlat(noise, seed, ChunkPos.ZERO,", "createForFlat(noise, seed,")
                        .replace("contains, fork, noise);","contains, fork, noise.sampler());")
                        .replace("26.3",version).replace("VanillaChest263","VanillaChest"+digits);
                    if (version.startsWith("26.1"))
                        text = text.replace("), null, new NotificationManager());","));")
                                   .replace("notificationManager().setServer(this);","");
                    Files.writeString(source,text);
                }
            }
            Files.createFile(directory.resolve("server.properties"));
            String main = source.toString();
            int processors = 4;
            if (digits.equals("264")) {
                processors = Math.min(8, Runtime.getRuntime().availableProcessors());
                // Use the packaged Java 25 helper only for its matching source.
                // A development build can still use the Java source launcher.
                Path helper = Path.of("target", "classes", "chest264").toAbsolutePath();
                if (Files.isRegularFile(helper.resolve("VanillaChest264.class"))
                        && Files.isRegularFile(helper.resolve("VanillaChest264$LocalBiomes.class"))
                        && Files.isRegularFile(helper.resolve(source.getFileName()))
                        && Files.mismatch(source, helper.resolve(source.getFileName())) == -1) {
                    classpath += System.getProperty("path.separator") + helper;
                    main = "VanillaChest264";
                }
            }
            process = new ProcessBuilder(java, "-Xmx2g", "-XX:ActiveProcessorCount=" + processors, "-cp", classpath,
                                         main)
                .directory(directory.toFile()).redirectError(directory.resolve("generator.log").toFile()).start();
            reader = new BufferedReader(new InputStreamReader(process.getInputStream(), StandardCharsets.UTF_8));
            writer = new BufferedWriter(new OutputStreamWriter(process.getOutputStream(), StandardCharsets.UTF_8));
        } catch (IOException ex) {
            try {
                close();
            } catch (IOException cleanup) {
                ex.addSuppressed(cleanup);
            }
            throw ex;
        }
    }

    private String minecraftClasspath() throws IOException {
        String override = System.getenv("HELIXSEED_MC" + digits + "_CLASSPATH");
        if (override != null && !override.isBlank()) return override;
        String prismRoot = System.getenv("PRISM_ROOT");
        if (prismRoot == null) {
            String appData = System.getenv("APPDATA");
            if (appData == null) throw new IOException("Set PRISM_ROOT or HELIXSEED_MC" + digits + "_CLASSPATH for Minecraft " + version);
            var defaultRoot = Path.of(appData, "PrismLauncher");
            var localRoot = Path.of("target", "minecraft-" + version + "-root.txt");
            boolean installed = Files.isRegularFile(defaultRoot.resolve("meta/net.minecraft/" + version + ".json"))
                && Files.isRegularFile(defaultRoot.resolve("libraries/com/mojang/minecraft/" + version
                    + "/minecraft-" + version + "-client.jar"));
            prismRoot = !installed && Files.isRegularFile(localRoot)
                ? Files.readString(localRoot).trim() : defaultRoot.toString();
        }
        var prism = Path.of(prismRoot).toAbsolutePath();
        var libraries = prism.resolve("libraries");
        var client = libraries.resolve("com/mojang/minecraft/" + version + "/minecraft-" + version + "-client.jar");
        var metadata = prism.resolve("meta/net.minecraft/" + version + ".json");
        if (!Files.isRegularFile(client) || !Files.isRegularFile(metadata)) {
            throw new IOException("Install Minecraft " + version + " and its libraries with PrismLauncher or set HELIXSEED_MC" + digits + "_CLASSPATH");
        }
        var entries = new ArrayList<String>();
        entries.add(client.toString());
        try (var json = Files.newBufferedReader(metadata)) {
            var dependencies = JsonParser.parseReader(json).getAsJsonObject().getAsJsonArray("libraries");
            for (var dependency : dependencies) {
                var downloads = dependency.getAsJsonObject().getAsJsonObject("downloads");
                if (downloads == null || !downloads.has("artifact")) continue;
                var url = downloads.getAsJsonObject("artifact").get("url").getAsString();
                var file = libraries.resolve(java.net.URI.create(url).getPath().substring(1));
                if (Files.isRegularFile(file)) entries.add(file.toString());
            }
        }
        return String.join(java.io.File.pathSeparator, entries);
    }

    @Override
    public void close() throws IOException {
        if (process != null) {
            try {
                writer.close();
                if (!process.waitFor(15, TimeUnit.SECONDS)) {
                    process.destroyForcibly();
                    process.waitFor();
                }
            } catch (InterruptedException interrupted) {
                process.destroyForcibly();
                Thread.currentThread().interrupt();
                throw new IOException("Interrupted while closing Minecraft " + version, interrupted);
            } finally {
                reader.close();
                process = null;
            }
        }
        if (directory != null) {
            List<Path> files;
            try (var paths = Files.walk(directory)) {
                files = paths.sorted(Comparator.reverseOrder()).toList();
            }
            for (var file : files) Files.deleteIfExists(file);
            directory = null;
        }
    }
}
