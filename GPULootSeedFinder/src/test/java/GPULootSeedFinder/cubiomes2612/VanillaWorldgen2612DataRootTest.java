package GPULootSeedFinder.cubiomes2612;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.Test;

final class VanillaWorldgen2612DataRootTest {
    @Test
    void resolvesDecompiledSrcDataLayout() {
        Path root = Path.of(System.getProperty("user.home"), "Desktop", "Minecraft-Decompiled-26.1.2");
        Path expected = root.resolve("src/data/minecraft");
        Assumptions.assumeTrue(Files.isDirectory(expected.resolve("worldgen")));

        assertEquals(expected, VanillaWorldgen2612.existingDataRoot(root).orElseThrow());
        assertEquals(expected, VanillaWorldgen2612.existingDataRoot(expected).orElseThrow());
    }
}
