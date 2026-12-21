import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.EndPortalFrameBlock;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.levelgen.structure.structures.StrongholdPieces;

// Independent reference for verify_stronghold_settings.py. Inspect the full room
// through ServerLevel in a fresh default world, including every vertical layer.
class StrongholdFramesOracle {
    public static void main(String[] args) throws Exception {
        var out = System.out;
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        if (!SharedConstants.getCurrentVersion().id().equals(args[0])) throw new IllegalStateException();
        long seed = args.length == 3 ? Long.parseLong(args[1]) : 0L;
        try (var server = VanillaChestVERSION.openFixture(seed)) {
            var level = server.getLevel(Level.OVERWORLD);
            int[][] chunks = args[0].equals("26.4")
                ? new int[][] {{-13, -106}, {124, 57}, {-87, 71}}
                : new int[][] {{-13, -106}};
            if (args.length == 3) {
                var set = level.registryAccess().lookupOrThrow(net.minecraft.core.registries.Registries.STRUCTURE_SET)
                    .getValue(net.minecraft.resources.Identifier.withDefaultNamespace("strongholds"));
                var placement = (net.minecraft.world.level.levelgen.structure.placement.ConcentricRingsStructurePlacement)set.placement();
                chunks = level.getChunkSource().getGeneratorState().getRingPositionsFor(placement).stream()
                    .limit(Integer.parseInt(args[2])).map(c -> new int[]{c.x(), c.z()}).toArray(int[][]::new);
            }
            for (var c : chunks) {
                var chunk = level.getChunk(c[0], c[1], ChunkStatus.STRUCTURE_STARTS, true);
                for (var start : chunk.getAllStarts().values()) {
                    int libraries = 0;
                    for (var piece : start.getPieces()) {
                        if (piece instanceof StrongholdPieces.Library) libraries++;
                    }
                    for (var piece : start.getPieces()) {
                        if (!(piece instanceof StrongholdPieces.PortalRoom)) continue;
                        var box = piece.getBoundingBox();
                        int eyes = 0, frames = 0;
                        for (var pos : BlockPos.betweenClosed(box.minX(), box.minY(), box.minZ(),
                                box.maxX(), box.maxY(), box.maxZ())) {
                            var state = level.getBlockState(pos);
                            if (state.is(Blocks.END_PORTAL_FRAME)) {
                                frames++;
                                if (state.getValue(EndPortalFrameBlock.HAS_EYE)) eyes++;
                            }
                        }
                        out.println("ROOM " + c[0] + " " + c[1] + " " + frames + " " + eyes + " " + libraries);
                    }
                }
            }
        }
        System.exit(0);
    }
}
