// Use the installed game's registries, worldgen RNG and item table directly.
// No scanner data or structure placement constants are used in this oracle.
import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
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

class TreasureOracle264 {
    public static void main(String[] args) throws Exception {
        var result=System.out;
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        try (var server=VanillaChest264.openFixture(0L)) {
            var level=server.getLevel(Level.OVERWORLD);
            var structures=level.registryAccess().lookupOrThrow(Registries.STRUCTURE);
            boolean pyramid=args.length>1;
            var treasure=structures.getValue(Identifier.withDefaultNamespace(pyramid ? "desert_pyramid" : "buried_treasure"));
            int index=structures.stream().filter(s -> s.step()==treasure.step()).toList().indexOf(treasure);
            int step=treasure.step().ordinal();
            result.println("FEATURE "+index+" "+step);
            var rng=new WorldgenRandom(new XoroshiroRandomSource(0L));
            var table=server.reloadableRegistries().getLootTable(pyramid ? BuiltInLootTables.DESERT_PYRAMID : BuiltInLootTables.BURIED_TREASURE);
            var random=new java.util.Random(264);
            for (int i=0;i<Integer.parseInt(args[0]);i++) {
                long seed=random.nextLong();
                int x=random.nextInt(4001)-2000,z=random.nextInt(4001)-2000;
                long decoration=rng.setDecorationSeed(seed,x*16,z*16);
                rng.setFeatureSeed(decoration,index,step);
                if(pyramid) rng.nextInt(3);
                StringBuilder row=new StringBuilder("ROLL "+seed+" "+x+" "+z);
                for (int k=0;k<(pyramid ? 4 : 1);++k) {
                    long chestSeed=rng.nextLong();
                    var chest=new SimpleContainer(27);
                    var params=new LootParams.Builder(level)
                        .withParameter(LootContextParams.ORIGIN,new Vec3(x*16+9.5,50.5,z*16+9.5));
                    table.fill(chest,params.create(LootContextParamSets.CHEST),chestSeed);
                    row.append(" ").append(chestSeed).append(" ").append(VanillaChest264.slots(chest));
                }
                result.println(row);
            }
        }
        System.exit(0);
    }
}
