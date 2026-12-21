import java.io.*;
import java.nio.file.*;
import java.util.*;
import net.minecraft.SharedConstants;
import net.minecraft.commands.Commands;
import net.minecraft.core.*;
import net.minecraft.core.registries.*;
import net.minecraft.server.*;
import net.minecraft.server.dedicated.*;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.notifications.NotificationManager;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.packs.repository.*;
import net.minecraft.server.permissions.LevelBasedPermissionSet;
import net.minecraft.util.Util;
import net.minecraft.util.datafix.DataFixers;
import net.minecraft.world.*;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.*;
import net.minecraft.world.level.biome.BiomeManager;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.chunk.ProtoChunk;
import net.minecraft.world.level.chunk.ChunkGeneratorStructureState;
import net.minecraft.resources.Identifier;
import net.minecraft.world.level.chunk.status.ChunkPyramid;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.dimension.LevelStem;
import net.minecraft.world.level.levelgen.*;
import net.minecraft.world.level.levelgen.presets.WorldPresets;
import net.minecraft.world.level.levelgen.structure.*;
import net.minecraft.world.level.storage.*;
import net.minecraft.world.level.storage.loot.*;
import net.minecraft.world.level.storage.loot.parameters.*;
import net.minecraft.world.phys.Vec3;
import com.mojang.authlib.services.ServicesKeySet;

// Loaded only by Java 25 with the official 26.3 client on the classpath.
class VanillaChest263 extends DedicatedServer {
    private final LevelStorageSource.LevelStorageAccess access;
    private final Path scratch;
    private final Map<ResourceKey<Level>, ServerLevel> dimensions = new HashMap<>();

    private VanillaChest263(LevelStorageSource.LevelStorageAccess access, PackRepository packs, WorldStem stem,
                            Path scratch, DedicatedServerSettings settings) {
        super(Thread.currentThread(), access, packs, stem, Optional.empty(),
              settings, DataFixers.getDataFixer(),
              new Services(null, ServicesKeySet.EMPTY, null, null, null), null, new NotificationManager());
        this.access = access;
        this.scratch = scratch;
        notificationManager().setServer(this);
        setPlayerList(new DedicatedPlayerList(this, registries(), playerDataStorage));
        if (scratch == null) createLevels();
    }

    private ServerLevel dimension(ResourceKey<Level> key) {
        if (scratch == null) return getLevel(key);
        return dimensions.computeIfAbsent(key, dimension -> {
            var stemKey = dimension == Level.NETHER ? LevelStem.NETHER : dimension == Level.END ? LevelStem.END : LevelStem.OVERWORLD;
            var stem = registryAccess().lookupOrThrow(Registries.LEVEL_STEM).getValue(stemKey);
            var overworld = getWorldData().overworldData();
            ServerLevelData data = dimension == Level.OVERWORLD ? overworld : new DerivedLevelData(getWorldData(), overworld);
            var level = new ServerLevel(this, Util.backgroundExecutor(), access, data, dimension, stem, false,
                                       BiomeManager.obfuscateSeed(getWorldGenSettings().options().seed()), List.of(), false);
            level.noSave = true;
            return level;
        });
    }

    @Override
    public ServerLevel getLevel(ResourceKey<Level> key) {
        return scratch == null ? super.getLevel(key) : dimensions.get(key);
    }

    private static WorldStem load(PackRepository packs, long seed) throws Exception {
        var config = new WorldLoader.InitConfig(new WorldLoader.PackConfig(packs, WorldDataConfiguration.DEFAULT, true, true),
                                                Commands.CommandSelection.DEDICATED, LevelBasedPermissionSet.OWNER);
        return Util.<WorldStem>blockUntilDone(executor -> WorldLoader.load(config, context -> {
            var dims = WorldPresets.createNormalWorldDimensions(context.datapackWorldRegistries());
            var complete = dims.bake(context.datapackDimensions().lookupOrThrow(Registries.LEVEL_STEM));
            var settings = new LevelSettings("HelixSeed", GameType.SURVIVAL, LevelSettings.DifficultySettings.DEFAULT,
                                             false, context.dataConfiguration());
            var data = new PrimaryLevelData(settings, complete.specialWorldProperty(), complete.lifecycle());
            data.setInitialized(true);
            var gen = new WorldGenSettings(new WorldOptions(seed, true, false), dims);
            return new WorldLoader.DataLoadOutput<>(new LevelDataAndDimensions.WorldDataAndGenSettings(data, gen),
                                                    complete.dimensionsRegistryAccess());
        }, WorldStem::new, Util.backgroundExecutor(), executor)).get();
    }

    // The normal world preset and datapack registries are immutable during a scan.
    // Only the seed-specific level data and generation caches are replaced.
    @SuppressWarnings("deprecation")
    private static VanillaChest263 seedContext(WorldStem template, PackRepository packs, DedicatedServerSettings settings, long seed)
        throws Exception {
        var info = template.worldDataAndGenSettings();
        var original = (PrimaryLevelData) info.data();
        var data = new PrimaryLevelData(original.getLevelSettings(), PrimaryLevelData.SpecialWorldProperty.NONE, original.worldGenSettingsLifecycle());
        data.setInitialized(true);
        var gen = new WorldGenSettings(new WorldOptions(seed, true, false), info.genSettings().dimensions());
        var world = new LevelDataAndDimensions.WorldDataAndGenSettings(data, gen);
        var stem = new WorldStem(template.resourceManager(), template.dataPackResources(), template.registries(), world);

        Path scratch = Files.createTempDirectory(Path.of(".").toAbsolutePath(), "seed-");
        var access = LevelStorageSource.createDefault(scratch).validateAndCreateAccess("world");
        try {
            return new VanillaChest263(access, packs, stem, scratch, settings);
        } catch (RuntimeException failure) {
            try {
                access.close();
            } catch (IOException closeFailure) {
                failure.addSuppressed(closeFailure);
            }
            throw failure;
        }
    }

    private void discardSeed() throws IOException {
        try {
            for (var level : dimensions.values()) level.close();
            getDataStorage().close();
        } finally {
            access.close();
        }
        // This tree was created for the single seed by seedContext.
        try (var entries = Files.walk(scratch)) {
            for (var path : entries.sorted(Comparator.reverseOrder()).toList()) Files.deleteIfExists(path);
        }
    }

    static boolean matchesStart(String source, String id) {
        return switch (source) {
            case "ruined_portal" -> id.equals(source) || id.startsWith("ruined_portal_");
            case "shipwreck" -> id.equals(source) || id.equals("shipwreck_beached");
            case "trail_ruin" -> id.equals("trail_ruins");
            case "ocean_monument" -> id.equals("monument");
            case "jungle_temple" -> id.equals("jungle_pyramid");
            case "woodland_mansion" -> id.equals("mansion");
            case "abandoned_camp" -> id.startsWith("abandoned_camp_");
            case "nether_complex" -> id.equals("fortress") || id.equals("bastion_remnant");
            case "ocean_ruin" -> id.equals("ocean_ruin_cold") || id.equals("ocean_ruin_warm");
            case "mineshaft" -> id.equals("mineshaft") || id.equals("mineshaft_mesa");
            case "stronghold_libraries", "stronghold_eyes" -> id.equals("stronghold");
            case "village_weaponsmith", "village_settings" -> id.startsWith("village_");
            default -> id.equals(source);
        };
    }

    static boolean matchesTable(String source, String table) {
        if (source.equals("village_weaponsmith")) return table.equals("chests/village/village_weaponsmith");
        if (source.equals("shipwreck")) return table.startsWith("chests/shipwreck_");
        if (source.startsWith("ruined_portal")) return table.equals("chests/ruined_portal");
        return table.equals("chests/" + source);
    }

    static String slots(Container c) {
        var slots = new StringJoiner(";");
        for (int i = 0; i < c.getContainerSize(); i++) {
            ItemStack stack = c.getItem(i);
            slots.add(stack.isEmpty() ? "_" : BuiltInRegistries.ITEM.getKey(stack.getItem()).getPath() + ":" + stack.getCount());
        }
        return slots.toString();
    }

    private ServerLevel levelFor(String source) {
        return dimension(switch (source) {
            case "nether_complex", "ruined_portal_nether", "nether_fossil", "fortress", "bastion_remnant" -> Level.NETHER;
            case "end_city" -> Level.END;
            default -> Level.OVERWORLD;
        });
    }

    // Only the normal preset, templates and height limits come from the host
    // level. Placement and generation both use the requested full world seed.
    private boolean starts(ServerLevel level, StructureSet set, String source, long seed, ChunkPos chunk) {
        var generator = (NoiseBasedChunkGenerator) level.getChunkSource().getGenerator();
        var registry = level.registryAccess();
        var structures = registry.lookupOrThrow(Registries.STRUCTURE);
        var noises = registry.lookupOrThrow(Registries.NOISE);
        var noise = RandomState.create(noises, seed, generator.generatorSettings().value());
        // The stock 26.3 generator owns the weighted variant order and
        // retries. Limit it to the requested set, on an empty scratch chunk.
        var sets = registry.lookupOrThrow(Registries.STRUCTURE_SET);
        var state = ChunkGeneratorStructureState.createForFlat(noise, seed, ChunkPos.ZERO,
            generator.getBiomeSource(), java.util.stream.Stream.of(sets.wrapAsHolder(set)));
        var proto = new ProtoChunk(chunk, net.minecraft.world.level.chunk.UpgradeData.EMPTY,
            level, level.palettedContainerFactory(), null);
        generator.createStructures(registry, state, level.structureManager(), proto,
            getStructureTemplateManager(), level.dimension());
        for (var entry : proto.getAllStarts().entrySet()) {
            if (entry.getValue().isValid() && matchesStart(source, structures.getKey(entry.getKey()).getPath())) return true;
        }
        return false;
    }

    private String ringBatch(String[] fields) {
        var level = dimension(Level.OVERWORLD);
        var generator = (NoiseBasedChunkGenerator) level.getChunkSource().getGenerator();
        var noises = level.registryAccess().lookupOrThrow(Registries.NOISE);
        var set = level.registryAccess().lookupOrThrow(Registries.STRUCTURE_SET)
            .getValue(Identifier.withDefaultNamespace("strongholds"));
        var rings = (net.minecraft.world.level.levelgen.structure.placement.ConcentricRingsStructurePlacement)set.placement();
        var results = new String[(fields.length - 1) / 5];
        java.util.stream.IntStream.range(0, results.length).parallel().forEach(i -> {
            int offset = 1 + i * 5;
            long seed = Long.parseLong(fields[offset + 1]);
            int x = Integer.parseInt(fields[offset + 2]), z = Integer.parseInt(fields[offset + 3]);
            var fork = new LegacyRandomSource(Long.parseLong(fields[offset + 4]));
            var noise = RandomState.create(noises, seed, generator.generatorSettings().value());
            var found = generator.getBiomeSource().findBiomeHorizontal(x + 8, 0, z + 8, 112,
                rings.preferredBiomes()::contains, fork, noise);
            if (found != null) {
                x = found.getFirst().getX() & ~15;
                z = found.getFirst().getZ() & ~15;
            }
            // Every overworld biome permits the stronghold start, and piece
            // generation retries until it contains a portal room.
            results[i] = fields[offset] + " " + x + " " + z;
        });
        return String.join(" ", results);
    }

    private String startBatch(String[] fields) {
        String source = fields[2];
        var level = levelFor(source);
        var set = level.registryAccess().lookupOrThrow(Registries.STRUCTURE_SET)
            .getValue(Identifier.withDefaultNamespace(fields[1]));
        if (set == null) throw new IllegalArgumentException("Unknown structure set " + fields[1]);
        var bits = new char[(fields.length - 3) / 3];
        var tasks = java.util.stream.IntStream.range(0, bits.length);
        // The 26.3 template caches are mutated by generation on the server thread.
        tasks.forEach(i -> {
            int offset = 3 + i * 3;
            var chunk = new ChunkPos(Integer.parseInt(fields[offset + 1]) >> 4, Integer.parseInt(fields[offset + 2]) >> 4);
            bits[i] = starts(level, set, source, Long.parseLong(fields[offset]), chunk) ? '1' : '0';
        });
        return new String(bits);
    }

    // CUDA supplies the NoiseSpawnFinder chunk. Use complete decorated
    // chunks for the server's final safe-block search, in vanilla order.
    private String worldSpawn(int cx, int cz) {
        var level = dimension(Level.OVERWORLD);
        int x=0, z=0, dx=0, dz=-1;
        for (int i=0; i<121; ++i) {
            var pos = net.minecraft.server.level.PlayerSpawnFinder.getSpawnPosInChunk(
                level, new ChunkPos(cx+x,cz+z));
            if (pos != null) return pos.getX()+" "+pos.getZ();
            if (x==z || (x<0 && x==-z) || (x>0 && x==1-z)) {
                int prev=dx;
                dx=-dz;
                dz=prev;
            }
            x+=dx;
            z+=dz;
        }
        return (cx*16+8)+" "+(cz*16+8);
    }

    String inspect(String requested, int x, int z, boolean open) {
        boolean typeOnly = requested.startsWith("type_");
        boolean cover = requested.startsWith("cover_");
        boolean pointOnly = cover || requested.startsWith("point_");
        String source = pointOnly ? requested.substring(6) : typeOnly ? requested.substring(5) : requested;
        ServerLevel level = levelFor(source);
        var chunk = level.getChunk(x >> 4, z >> 4, ChunkStatus.STRUCTURE_STARTS, true);
        var structures = level.registryAccess().lookupOrThrow(Registries.STRUCTURE);
        for (var entry : chunk.getAllStarts().entrySet()) {
            var start = entry.getValue();
            String id = structures.getKey(entry.getKey()).getPath();
            if (!start.isValid() || !matchesStart(source, id)) continue;
            if (pointOnly) {
                if (start.getPieces().isEmpty()) return "-";
                var piece = start.getPieces().getFirst();
                // Some pieces, including wrecks and pyramids, move vertically
                // during decoration. Read their bounds after that step.
                var initial = piece.getBoundingBox().getCenter();
                var decorated = level.getChunk(initial.getX() >> 4, initial.getZ() >> 4, ChunkStatus.FEATURES, true);
                var center = piece.getBoundingBox().getCenter();
                String kind = "first_piece";
                if (source.equals("buried_treasure")) {
                    // Its original piece uses a placeholder height of 90 until
                    // decoration finds a floor. Report Y only for a real chest.
                    if (!decorated.getBlockState(center).is(net.minecraft.world.level.block.Blocks.CHEST)) return "-";
                    kind = "treasure_chest";
                }
                if (cover) {
                    // Ignore the structure's own ceiling by sampling the unmodified column.
                    int y = center.getY();
                    var chunks = level.getChunkSource();
                    var column = chunks.getGenerator().getBaseColumn(center.getX(), center.getZ(), level, chunks.randomState());
                    var solid = net.minecraft.world.level.levelgen.Heightmap.Types.OCEAN_FLOOR_WG.isOpaque();
                    boolean roof = false;
                    for (int h = y + 1; h <= level.getMaxY(); ++h) {
                        if (solid.test(column.getBlock(h))) { roof = true; break; }
                    }
                    boolean air = column.getBlock(y).isAir() || column.getBlock(y + 1).isAir();
                    kind += !roof ? " surface" : air ? " cave" : " buried";
                }
                return center.getX() + " " + center.getY() + " " + center.getZ() + " " + kind;
            }
            if (typeOnly) return id + "\t";
            if (source.equals("stronghold_libraries") || source.equals("stronghold_eyes")) {
                int libraries = 0;
                net.minecraft.world.level.levelgen.structure.BoundingBox room = null;
                for (var piece : start.getPieces()) {
                    if (piece instanceof net.minecraft.world.level.levelgen.structure.structures.StrongholdPieces.Library)
                        libraries++;
                    if (piece instanceof net.minecraft.world.level.levelgen.structure.structures.StrongholdPieces.PortalRoom)
                        room = piece.getBoundingBox();
                }
                if (source.equals("stronghold_libraries")) return libraries + " -1";
                if (room == null) return "-";
                // A portal can cross chunk boundaries. Read the actual decorated
                // frame blocks in each chunk, at local Y=3 in the portal room.
                int eyes = 0, frames = 0;
                for (int cx = room.minX() >> 4; cx <= room.maxX() >> 4; cx++) {
                    for (int cz = room.minZ() >> 4; cz <= room.maxZ() >> 4; cz++) {
                        var decorated = level.getChunk(cx, cz, ChunkStatus.FEATURES, true);
                        for (int px = Math.max(room.minX(), cx*16); px <= Math.min(room.maxX(), cx*16+15); px++) {
                            for (int pz = Math.max(room.minZ(), cz*16); pz <= Math.min(room.maxZ(), cz*16+15); pz++) {
                                var state = decorated.getBlockState(new net.minecraft.core.BlockPos(px, room.minY()+3, pz));
                                if (!state.is(net.minecraft.world.level.block.Blocks.END_PORTAL_FRAME)) continue;
                                frames++;
                                if (state.getValue(net.minecraft.world.level.block.EndPortalFrameBlock.HAS_EYE)) eyes++;
                            }
                        }
                    }
                }
                return frames == 12 ? libraries + " " + eyes : "-";
            }
            if (source.equals("village_settings")) {
                // Inspect this start before chest decoration. Abandoned villages
                // use a zombie town center even when individual houses are shared.
                var names = new StringJoiner("|");
                for (var piece : start.getPieces()) {
                    if (piece instanceof net.minecraft.world.level.levelgen.structure.PoolElementStructurePiece pool) {
                        names.add(pool.getElement().toString());
                    }
                }
                if (names.length() == 0) throw new IllegalStateException("Missing village pieces");
                return id + "|" + names;
            }
            var result = new StringJoiner("|");
            var chunks = new TreeSet<Long>();
            for (var piece : start.getPieces()) {
                var box = piece.getBoundingBox();
                for (int cx = box.minX() >> 4; cx <= (box.maxX() >> 4); cx++)
                    for (int cz = box.minZ() >> 4; cz <= (box.maxZ() >> 4); cz++)
                        chunks.add(ChunkPos.pack(cx, cz));
            }
            if (!open) {
                // Adjacent decoration can write into these chunks. Complete that
                // neighborhood before inspecting the containers, as FULL would.
                int radius = ChunkPyramid.GENERATION_PYRAMID.getStepTo(ChunkStatus.FEATURES).blockStateWriteRadius();
                for (long key : chunks) {
                    int cx = ChunkPos.getX(key);
                    int cz = ChunkPos.getZ(key);
                    for (int dx = -radius; dx <= radius; dx++) {
                        for (int dz = -radius; dz <= radius; dz++) {
                            level.getChunk(cx + dx, cz + dz, ChunkStatus.FEATURES, true);
                        }
                    }
                }
            }
            for (long key : chunks) {
                int cx = ChunkPos.getX(key);
                int cz = ChunkPos.getZ(key);
                var decorated = level.getChunk(cx, cz, open ? ChunkStatus.FULL : ChunkStatus.FEATURES, true);
                for (var pos : new TreeSet<>(decorated.getBlockEntitiesPos())) {
                    BlockEntity entity;
                    if (open) {
                        entity = level.getBlockEntity(pos);
                    } else {
                        entity = ((ProtoChunk) decorated).getBlockEntity(pos);
                        if (entity == null) {
                            var tag = decorated.getBlockEntityNbt(pos);
                            if (tag == null || !tag.contains("LootTable")) continue;
                            entity = BlockEntity.loadStatic(pos, decorated.getBlockState(pos), tag, level.registryAccess());
                        }
                    }
                    if (!(entity instanceof RandomizableContainer chest)) continue;
                    var table = chest.getLootTable();
                    if (table == null || !matchesTable(source, table.identifier().getPath())) continue;
                    if (source.equals("desert_pyramid")) {
                        // The chamber lies below the piece bounds. Its four
                        // offsets from the center are invariant under rotation.
                        var box = start.getPieces().getFirst().getBoundingBox();
                        int dx = pos.getX() - (box.minX() + 10);
                        int dz = pos.getZ() - (box.minZ() + 10);
                        if (pos.getY() != box.minY() - 11 || dx*dx + dz*dz != 4) continue;
                    } else if (start.getPieces().stream().noneMatch(p -> p.getBoundingBox().isInside(pos))) continue;
                    if (chest.getLootTableSeed() == 0) throw new IllegalStateException("Chest has no deterministic loot seed at " + pos);
                    Container inventory;
                    if (open) {
                        chest.unpackLootTable(null);
                        inventory = chest;
                    } else {
                        var params = new LootParams.Builder(level).withParameter(LootContextParams.ORIGIN, Vec3.atCenterOf(pos));
                        inventory = new SimpleContainer(chest.getContainerSize());
                        reloadableRegistries().getLootTable(table).fill(inventory, params.create(LootContextParamSets.CHEST), chest.getLootTableSeed());
                    }
                    result.add(table.identifier().getPath() + "@" + pos.getX() + "," + pos.getY() + "," + pos.getZ() + "@" + slots(inventory));
                }
            }
            return id + "\t" + result;
        }
        return "-\t";
    }

    private static void serve(BufferedReader in, PrintStream protocol, WorldStem template, PackRepository packs,
                              DedicatedServerSettings settings) throws IOException {
        VanillaChest263 current = null;
        long currentSeed = 0;
        try {
            for (String line; (line = in.readLine()) != null;) {
                try {
                    String[] fields = line.split("\t", -1);
                    if (fields[0].equals("STARTS") || fields[0].equals("RINGS")) {
                        if (current == null) {
                            current = seedContext(template, packs, settings, 0);
                            currentSeed = 0;
                        }
                        protocol.println("HELIX\t" + (fields[0].equals("RINGS")
                            ? current.ringBatch(fields) : current.startBatch(fields)));
                        continue;
                    }
                    long seed = Long.parseLong(fields[0]);
                    if (current == null || seed != currentSeed) {
                        if (current != null) {
                            var previous = current;
                            current = null;
                            previous.discardSeed();
                        }
                        current = seedContext(template, packs, settings, seed);
                        currentSeed = seed;
                    }
                    if (fields[1].equals("world_spawn")) {
                        protocol.println("HELIX\t" + current.worldSpawn(Integer.parseInt(fields[2]), Integer.parseInt(fields[3])));
                        continue;
                    }
                    protocol.println("HELIX\t" + current.inspect(fields[1], Integer.parseInt(fields[2]),
                                                                   Integer.parseInt(fields[3]), false));
                } catch (Exception ex) {
                    ex.printStackTrace(System.err);
                    protocol.println("HELIX_ERROR\t" + ex);
                }
            }
        } finally {
            if (current != null) current.discardSeed();
        }
    }

    // Full generation for the benchmark oracle.
    static VanillaChest263 openFixture(long seed) throws Exception {
        var settings = new DedicatedServerSettings(Path.of("server.properties"));
        var access = LevelStorageSource.createDefault(Path.of(".")).validateAndCreateAccess("world");
        var packs = ServerPacksSource.createPackRepository(access);
        return new VanillaChest263(access, packs, load(packs, seed), null, settings);
    }

    public static void main(String[] args) throws Exception {
        PrintStream protocol = System.out;
        SharedConstants.tryDetectVersion();
        if (!"26.3".equals(SharedConstants.getCurrentVersion().id())) throw new IOException("Expected Minecraft 26.3");
        Bootstrap.bootStrap();

        try (var in = new BufferedReader(new InputStreamReader(System.in))) {
            if (args.length == 0) {
                var settings = new DedicatedServerSettings(Path.of("server.properties"));
                var access = LevelStorageSource.createDefault(Path.of(".")).validateAndCreateAccess("world");
                try (access) {
                    var packs = ServerPacksSource.createPackRepository(access);
                    try (var template = load(packs, 0)) {
                        serve(in, protocol, template, packs, settings);
                    }
                }
            } else {
                // Fixture oracle: open the real container in a fresh full-chunk world.
                try (var server = openFixture(Long.parseLong(args[0]))) {
                    for (String line; (line = in.readLine()) != null;) {
                        var fields = line.split("\t");
                        protocol.println("HELIX\t" + server.inspect(fields[0], Integer.parseInt(fields[1]),
                                                                      Integer.parseInt(fields[2]), true));
                    }
                }
            }
        }
        System.exit(0);
    }
}
