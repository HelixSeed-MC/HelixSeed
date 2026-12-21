// Compare linked random-spread placements without using any scanner constants.
// Inputs are the local 26.4 game registry and rows on standard input.
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.stream.Stream;
import net.minecraft.SharedConstants;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.chunk.ChunkGeneratorStructureState;
import net.minecraft.core.registries.Registries;
import net.minecraft.data.registries.VanillaRegistries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.levelgen.structure.placement.RandomSpreadStructurePlacement;

class LinkedPlacementOracle264 {
    record Node(RandomSpreadStructurePlacement placement, int parent, int x, int z, int radius) {}

    static boolean check(long seed, Node[] nodes, int index, int x, int z) {
        Node node=nodes[index];
        var p=node.placement();
        int radius=node.radius();
        int span = p.spacing() * 16;
        for (int i = Math.floorDiv(x-radius, span); i <= Math.floorDiv(x+radius, span); i++)
            for (int j = Math.floorDiv(z-radius, span); j <= Math.floorDiv(z+radius, span); j++) {
                var chunk = p.getPotentialStructureChunk(seed, i*p.spacing(), j*p.spacing());
                var pos = p.getLocatePos(chunk);
                long dx = pos.getX()-x, dz = pos.getZ()-z;
                if (dx*dx + dz*dz > (long)radius*radius) continue;
                if (p.spacing()==1 && !p.isStructureChunk(ChunkGeneratorStructureState.createForFlat(
                        null,seed,ChunkPos.ZERO,null,Stream.empty()),chunk.x(),chunk.z())) continue;
                boolean ok=true;
                for (int k=index+1;k<nodes.length && ok;++k)
                    if (nodes[k].parent()==index) ok=check(seed,nodes,k,pos.getX(),pos.getZ());
                if (ok) return true;
            }
        return false;
    }

    public static void main(String[] args) throws Exception {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        var sets = VanillaRegistries.createWorldLookup().lookupOrThrow(Registries.STRUCTURE_SET);
        try (var in = new BufferedReader(new InputStreamReader(System.in))) {
            for (String line; (line=in.readLine())!=null;) {
                String[] r=line.split(" ");
                long first=Long.parseLong(r[0]);
                int n=Integer.parseInt(r[1]);
                Node[] nodes=new Node[(r.length-2)/5];
                for(int k=0;k<nodes.length;k++) {
                    int j=2+k*5;
                    var p=(RandomSpreadStructurePlacement)sets.getOrThrow(ResourceKey.create(
                        Registries.STRUCTURE_SET, Identifier.withDefaultNamespace(r[j]))).value().placement();
                    nodes[k]=new Node(p,Integer.parseInt(r[j+1]),Integer.parseInt(r[j+2]),
                                     Integer.parseInt(r[j+3]),Integer.parseInt(r[j+4]));
                }
                var bits=new StringBuilder(n);
                for (int i=0;i<n;++i) {
                    boolean ok=true;
                    for (int k=0;k<nodes.length && ok;k++)
                        if(nodes[k].parent()<0) ok=check(first+i,nodes,k,nodes[k].x(),nodes[k].z());
                    bits.append(ok ? '1' : '0');
                }
                System.out.println("PAIR "+bits);
            }
        }
        System.exit(0);
    }
}
