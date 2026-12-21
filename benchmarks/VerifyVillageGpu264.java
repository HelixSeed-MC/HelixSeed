import GPULootSeedFinder.loot12111.VillageGpu264;
import GPULootSeedFinder.loot12111.VillageStart263;
import java.nio.file.Files;
import java.nio.file.Path;

// Replay VILLAGE lines produced by VillageStartOracle264, or CASE lines
// from RangeOracle264 villages. Use the same classpath as the Java worker.
class VerifyVillageGpu264 {
    public static void main(String[] args) throws Exception {
        for (String file : args) {
            var lines = Files.readAllLines(Path.of(file));
            var cases = lines.stream().filter(s -> s.startsWith("VILLAGE ") || s.startsWith("CASE "))
                .map(s -> s.split(" ")).toList();
            if (cases.isEmpty() || lines.stream().noneMatch(s -> s.startsWith("DONE " + cases.size() + " ")
                    || s.startsWith(cases.size() + " village candidate starts matched vanilla")))
                throw new AssertionError("Incomplete oracle log " + file);
            var batch = new VillageGpu264(cases.size());
            for (var c : cases)
                batch.add(Long.parseLong(c[1]), Integer.parseInt(c[2]), Integer.parseInt(c[3]));
            int[] masks = batch.evaluate();
            if (masks == null) throw new AssertionError("CUDA unavailable");
            int generated = 0, confirmed = 0, rejected = 0;
            for (int i = 0; i < masks.length; i++) {
                if (masks[i] == 0) rejected++;
                else if ((masks[i] >>> 10) != 0 && Integer.bitCount(masks[i] & 31) == 1) confirmed++;
                var c = cases.get(i);
                var actual = VillageStart263.variant(Long.parseLong(c[1]), Integer.parseInt(c[2]),
                    Integer.parseInt(c[3]), "26.4", masks[i]);
                if (!actual.equals(c[4])) throw new AssertionError(c[1] + " vanilla " + c[4] + " GPU " + actual);
                if (!actual.equals("-")) generated++;
            }
            System.out.printf("%s matched %d candidates (%d generated)%n", file, cases.size(), generated);
            System.out.printf("CUDA rejected %d, confirmed %d, CPU follow-up %d%n",
                rejected, confirmed, cases.size() - rejected - confirmed);
        }
    }
}
