package GPULootSeedFinder.loot12111;

import java.io.BufferedReader;
import java.io.InputStreamReader;

/** Base terrain at the inspected Y, using only HelixSeed's density and aquifer samplers. */
public final class AreaSlice {
    public static void main(String[] args) throws Exception {
        var input = new BufferedReader(new InputStreamReader(System.in));
        String line;
        while ((line = input.readLine()) != null) {
            String[] fields = line.split(" ");
            long seed = Long.parseLong(fields[0]);
            int x0 = Integer.parseInt(fields[1]) - 32;
            int y = Integer.parseInt(fields[2]);
            int z0 = Integer.parseInt(fields[3]) - 32;
            var terrain = new PortalTerrain263(seed, fields[4].equals("-1"), fields[5]);
            StringBuilder pixels = new StringBuilder(4096);
            for (int z = z0; z < z0 + 64; z++) {
                for (int x = x0; x < x0 + 64; x++) {
                    if (terrain.isOpaque(x, y, z, true)) pixels.append('s');
                    else if (terrain.isOpaque(x, y, z, false)) pixels.append('f');
                    else if (terrain.isOpaque(x, y - 1, z, true)) pixels.append('g');
                    else pixels.append('a');
                }
            }
            System.out.println(pixels);
        }
    }
}
