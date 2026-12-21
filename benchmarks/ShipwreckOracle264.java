// Ask vanilla for the selected template, rotated markers, decoration index
// and actual treasure rolls across random start chunks in both variants.
import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.SimpleContainer;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.Rotation;
import net.minecraft.world.level.levelgen.LegacyRandomSource;
import net.minecraft.world.level.levelgen.WorldgenRandom;
import net.minecraft.world.level.levelgen.XoroshiroRandomSource;
import net.minecraft.world.level.levelgen.structure.pieces.StructurePiecesBuilder;
import net.minecraft.world.level.levelgen.structure.structures.ShipwreckPieces;
import net.minecraft.world.level.storage.loot.BuiltInLootTables;
import net.minecraft.world.level.storage.loot.LootParams;
import net.minecraft.world.level.storage.loot.parameters.LootContextParamSets;
import net.minecraft.world.level.storage.loot.parameters.LootContextParams;
import net.minecraft.world.phys.Vec3;

class ShipwreckOracle264 {
    public static void main(String[] args) throws Exception {
        var result=System.out;
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        try (var server=VanillaChest264.openFixture(0L)) {
            var level=server.getLevel(Level.OVERWORLD);
            var structures=level.registryAccess().lookupOrThrow(Registries.STRUCTURE);
            var templates=server.getStructureTemplateManager();
            var choice=new WorldgenRandom(new LegacyRandomSource(0L));
            var rng=new WorldgenRandom(new XoroshiroRandomSource(0L));
            var table=server.reloadableRegistries().getLootTable(BuiltInLootTables.SHIPWRECK_TREASURE);
            var random=new java.util.Random(264);
            for (int beach=0; beach<2; ++beach) {
                var wreck=structures.getValue(Identifier.withDefaultNamespace(beach==1 ? "shipwreck_beached" : "shipwreck"));
                int index=structures.stream().filter(s -> s.step()==wreck.step()).toList().indexOf(wreck);
                for (int i=0;i<Integer.parseInt(args[0]);i++) {
                    long seed=random.nextLong();
                    int x=random.nextInt(4001)-2000,z=random.nextInt(4001)-2000;
                    choice.setLargeFeatureSeed(seed,x,z);
                    var pos=new BlockPos(x*16,90,z*16);
                    var piece=ShipwreckPieces.addRandomPiece(templates,pos,Rotation.getRandom(choice),
                        new StructurePiecesBuilder(),choice,beach==1);
                    var settings=piece.placeSettings();
                    var markers=piece.template().filterBlocks(pos,settings,Blocks.STRUCTURE_BLOCK);
                    var chests=piece.template().filterBlocks(pos,settings,Blocks.CHEST);
                    if (piece.isTooBigToFitInWorldGenRegion() || markers.size()!=chests.size())
                        throw new AssertionError("Unexpected template");
                    StringBuilder row=new StringBuilder("WRECK "+seed+" "+x+" "+z+" "+beach);
                    for (var marker : markers) {
                        if (!marker.nbt().getStringOr("metadata","").equals("treasure_chest")) continue;
                        var target=marker.pos();
                        int cx=target.getX()>>4,cz=target.getZ()>>4;
                        int local=0;
                        for(var chest : chests) {
                            if (chest.pos().getX()>>4==cx && chest.pos().getZ()>>4==cz) local++;
                        }
                        row.append(" ").append(cx).append(" ").append(cz).append(" ").append(local);
                        long decoration=rng.setDecorationSeed(seed,cx*16,cz*16);
                        rng.setFeatureSeed(decoration,index,wreck.step().ordinal());
                        if(beach==1 && i%2==1) rng.nextInt(3);
                        for (int j=0;j<local;j++) rng.nextLong();
                        long chestSeed=rng.nextLong();
                        var chest=new SimpleContainer(27);
                        var params=new LootParams.Builder(level)
                            .withParameter(LootContextParams.ORIGIN,Vec3.atCenterOf(target.below()));
                        table.fill(chest,params.create(LootContextParamSets.CHEST),chestSeed);
                        row.append(" ").append(chestSeed).append(" ").append(VanillaChest264.slots(chest));
                    }
                    result.println(row);
                }
            }
        }
        System.exit(0);
    }
}
