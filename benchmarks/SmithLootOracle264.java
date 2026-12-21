// Produce independent 26.4 rolls for positive and negative world and chunk
// coordinates. Use the actual registry indices, RNG and vanilla loot table.
import java.util.Random;
import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.SimpleContainer;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.levelgen.WorldgenRandom;
import net.minecraft.world.level.levelgen.XoroshiroRandomSource;
import net.minecraft.world.level.storage.loot.BuiltInLootTables;
import net.minecraft.world.level.storage.loot.LootParams;
import net.minecraft.world.level.storage.loot.parameters.LootContextParamSets;
import net.minecraft.world.level.storage.loot.parameters.LootContextParams;
import net.minecraft.world.phys.Vec3;

class SmithLootOracle264 {
    public static void main(String[] args) throws Exception {
        var result = System.out;
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        var seeds = new Random(1902337L);
        try (var server = VanillaChest264.openFixture(0L)) {
            var level = server.getLevel(Level.OVERWORLD);
            var structures = level.registryAccess().lookupOrThrow(Registries.STRUCTURE);
            var table = server.reloadableRegistries().getLootTable(BuiltInLootTables.VILLAGE_WEAPONSMITH);
            for (String style : new String[]{"plains", "desert", "savanna", "snowy", "taiga"}) {
                var key = ResourceKey.create(Registries.STRUCTURE, Identifier.withDefaultNamespace("village_"+style));
                var structure = structures.getOrThrow(key).value();
                var byStep = structures.stream().filter(it -> it.step()==structure.step()).toList();
                for (int i=0; i<Integer.parseInt(args[0]); ++i) {
                    int x=seeds.nextInt(3000000)-1500000, z=seeds.nextInt(3000000)-1500000;
                    long seed=seeds.nextLong();
                    var rng=new WorldgenRandom(new XoroshiroRandomSource(0L));
                    long base=rng.setDecorationSeed(seed,x*16,z*16);
                    rng.setFeatureSeed(base,byStep.indexOf(structure),structure.step().ordinal());
                    for (int j=0; j<4; ++j) {
                        var params=new LootParams.Builder(level)
                            .withParameter(LootContextParams.ORIGIN,Vec3.atCenterOf(new BlockPos(x*16,70,z*16)));
                        var inventory=new SimpleContainer(27);
                        long chestSeed=rng.nextLong();
                        table.fill(inventory,params.create(LootContextParamSets.CHEST),chestSeed);
                        result.println("SMITH "+seed+" "+x+" "+z+" "+style+" "+j+" "+chestSeed+" "+VanillaChest264.slots(inventory));
                    }
                }
            }
        }
        System.exit(0);
    }
}
