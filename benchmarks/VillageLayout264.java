import java.io.PrintWriter;
import java.util.ArrayList;
import java.util.List;
import java.util.TreeMap;
import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.JigsawBlock;
import net.minecraft.world.level.block.Rotation;
import net.minecraft.world.level.block.entity.JigsawBlockEntity;
import net.minecraft.world.level.levelgen.LegacyRandomSource;
import net.minecraft.world.level.levelgen.structure.pools.EmptyPoolElement;
import net.minecraft.world.level.levelgen.structure.pools.FeaturePoolElement;
import net.minecraft.world.level.levelgen.structure.pools.SinglePoolElement;
import net.minecraft.world.level.levelgen.structure.pools.StructureTemplatePool;

// Extract only the dimensions, attachment rules and weights needed by the scanner.
// Running against a real registry accounts for data fixes and template block order.
final class VillageLayout264 {
    static final class IdentityShuffle extends LegacyRandomSource {
        int expected;
        IdentityShuffle() { super(0); }
        @Override public int nextInt(int bound) {
            if (expected != 0 && expected != bound) throw new AssertionError("Unexpected shuffle");
            expected = bound - 1;
            return bound - 1;
        }
    }

    public static void main(String[] args) throws Exception {
        SharedConstants.tryDetectVersion();
        if (!SharedConstants.getCurrentVersion().id().equals("26.4")) throw new AssertionError("Expected 26.4");
        Bootstrap.bootStrap();
        try (var server = VanillaChest264.openFixture(0L); var out = new PrintWriter(args[0])) {
            var level = server.getLevel(Level.OVERWORLD);
            var templates = server.getStructureTemplateManager();
            var registry = level.registryAccess().lookupOrThrow(Registries.TEMPLATE_POOL);
            var structures = level.registryAccess().lookupOrThrow(Registries.STRUCTURE);
            for (var entry : structures.registryKeySet()) {
                var id = entry.identifier().getPath();
                if (!id.startsWith("village_")) continue;
                var structure = structures.getOrThrow(entry).value();
                var byStep = structures.stream().filter(it -> it.step() == structure.step()).toList();
                out.printf("DECORATION %s %d %d%n", id, byStep.indexOf(structure), structure.step().ordinal());
            }
            var pools = new TreeMap<String, StructureTemplatePool>();
            for (var key : registry.registryKeySet()) {
                var name = key.identifier().getPath();
                if (name.startsWith("village/") || name.equals("empty"))
                    pools.put(name, registry.getOrThrow(key).value());
            }
            var queue = new ArrayList<>(pools.keySet());
            for (int i = 0; i < queue.size(); i++) {
                String name = queue.get(i);
                var pool = pools.get(name);
                var fallback = pool.getFallback();
                var fallbackName = fallback.unwrapKey().orElseThrow().identifier().getPath();
                if (pools.putIfAbsent(fallbackName, fallback.value()) == null) queue.add(fallbackName);
                out.printf("POOL %s %s %d%n", name, fallbackName, pool.getMaxSize(templates));
                for (var row : pool.getTemplates()) {
                    var e = row.getFirst();
                    if (e == EmptyPoolElement.INSTANCE) {
                        out.printf("EMPTY %d%n", row.getSecond());
                        continue;
                    }
                    if (e.getCornerConstraint().isPresent() || e.getGroundLevelDelta() != 1)
                        throw new AssertionError(e);
                    String type = e instanceof SinglePoolElement t ? t.getTemplateLocation().getPath()
                        : e instanceof FeaturePoolElement ? "feature" : null;
                    if (type == null) throw new AssertionError(e);
                    var box = e.getBoundingBox(templates, BlockPos.ZERO, Rotation.NONE);
                    if (box.minX()!=0 || box.minY()!=0 || box.minZ()!=0) throw new AssertionError(box);
                    out.printf("PIECE %s %d %d %d %d %d%n", type, row.getSecond(), box.getXSpan(),
                        box.getYSpan(), box.getZSpan(), e.getProjection()==StructureTemplatePool.Projection.RIGID?1:0);
                    if (e instanceof SinglePoolElement t) {
                        var template = templates.get(t.getTemplateLocation()).orElseThrow();
                        var tag = template.save(new net.minecraft.nbt.CompoundTag());
                        if (tag.contains("palettes")) throw new AssertionError(type);
                        for (var block : tag.getListOrEmpty("blocks")) {
                            var rowTag = (net.minecraft.nbt.CompoundTag)block;
                            if (!rowTag.contains("nbt")) continue;
                            var nbt = rowTag.getCompoundOrEmpty("nbt");
                            String id = nbt.getStringOr("id", "-");
                            if (id.equals("minecraft:jigsaw")) continue;
                            var pos = rowTag.getListOrEmpty("pos");
                            out.printf("ENTITY %d %d %s %s%n", pos.getIntOr(0,-1), pos.getIntOr(2,-1),
                                id, nbt.getStringOr("LootTable", "-"));
                        }
                    }
                    var rng = new IdentityShuffle();
                    var links = e.getShuffledJigsawBlocks(templates, BlockPos.ZERO, Rotation.NONE, rng);
                    if (rng.expected != (links.size()>1?1:0)) throw new AssertionError(e);
                    for (var link : links) {
                        if (link.selectionPriority()!=0 || link.placementPriority()!=0)
                            throw new AssertionError("Nonzero priority in " + type);
                        var child = link.pool();
                        var childName = child.identifier().getPath();
                        if (!pools.containsKey(childName)) {
                            var ref = registry.get(child);
                            if (ref.isPresent()) {
                                pools.put(childName,ref.get().value());
                                queue.add(childName);
                            } else childName="empty";
                        }
                        var pos = link.pos();
                        out.printf("LINK %d %d %d %d %d %d %s %s %s%n", pos.getX(), pos.getY(), pos.getZ(),
                            JigsawBlock.getFrontFacing(link.state()).ordinal(), JigsawBlock.getTopFacing(link.state()).ordinal(),
                            link.jointType() == JigsawBlockEntity.JointType.ROLLABLE ? 1:0,
                            link.name(), link.target(), childName);
                    }
                }
            }
        }
        System.exit(0);
    }
}
