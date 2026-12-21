import GPULootSeedFinder.loot12111.RuinedPortal263;
import GPULootSeedFinder.loot12111.VillageGpu264;
import java.nio.file.Files;
import java.nio.file.Path;

// Replay the selected variant for each Overworld RangeOracle264 portal placement.
class VerifyPortalGpu264 {
    public static void main(String[] args) throws Exception {
        for (String file : args) {
            var lines = Files.readAllLines(Path.of(file));
            var cases = lines.stream().filter(s -> s.startsWith("CASE ")).map(s -> s.split(" ")).toList();
            if (cases.isEmpty() || lines.stream().noneMatch(s -> s.startsWith("DONE " + cases.size() + " ")))
                throw new AssertionError("Incomplete oracle log " + file);
            var batch = new VillageGpu264(cases.size(), true);
            for (var c : cases)
                batch.add(Long.parseLong(c[1]), Integer.parseInt(c[2]), Integer.parseInt(c[3]));
            int[] masks = batch.evaluate();
            if (masks == null) throw new AssertionError("CUDA unavailable");
            int generated = 0, proven = 0, rejected = 0;
            for (int i = 0; i < masks.length; i++) {
                var c = cases.get(i);
                long seed = Long.parseLong(c[1]);
                int x = Integer.parseInt(c[2]), z = Integer.parseInt(c[3]);
                String actual = RuinedPortal263.variant264(seed, x, z, masks[i]).map(v -> v.id).orElse("-");
                if (!actual.equals(c[4])) throw new AssertionError(seed + " vanilla " + c[4] + " GPU " + actual);
                if (masks[i] >= 0 && masks[i] >>> 8 != 0) proven++;
                if (masks[i] == RuinedPortal263.NO_PORTAL) rejected++;
                if (!actual.equals("-")) generated++;
            }
            System.out.printf("%s matched %d candidates (%d generated), GPU confirmed %d, rejected %d, CPU follow-up %d%n",
                file, cases.size(), generated, proven, rejected, cases.size() - proven - rejected);
            if (proven + rejected != cases.size()) throw new AssertionError("Unexpected CPU fallback");
        }
    }
}
