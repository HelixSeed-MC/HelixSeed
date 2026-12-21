package GPULootSeedFinder.loot12111;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Random;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

final class ExactAccuracyTest {
    @BeforeAll
    static void configure2612Data() {
        Path root = Path.of(System.getProperty("user.home"), "Desktop", "Minecraft-Decompiled-26.1.2");
        Assumptions.assumeTrue(
            Files.isRegularFile(root.resolve("src/data/minecraft/enchantment/aqua_affinity.json")),
            "Minecraft 26.1.2 registry data is not available"
        );
        System.setProperty("helixseed.mc2612.decompiledRoot", root.toString());
    }

    @Test
    void featureIndicesFollow2612RegistryOrder() {
        assertEquals(0, ExactWorldgenLootResolver.undergroundStructureFeatureIndex2612("buried_treasure"));
        assertEquals(1, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("desert_pyramid"));
        assertEquals(10, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("ruined_portal"));
        assertEquals(13, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("ruined_portal_mountain"));
        assertEquals(14, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("ruined_portal_nether"));
        assertEquals(15, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("ruined_portal_ocean"));
        assertEquals(16, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("ruined_portal_swamp"));
        assertEquals(17, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("shipwreck"));
        assertEquals(18, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("shipwreck_beached"));
        assertEquals(21, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("village_desert"));
        assertEquals(22, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("village_plains"));
        assertEquals(23, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("village_savanna"));
        assertEquals(24, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("village_snowy"));
        assertEquals(25, ExactWorldgenLootResolver.surfaceStructureFeatureIndex2612("village_taiga"));
    }

    @Test
    void explicitOptionsAreFilteredBySupportedItems() {
        assertEquals(
            List.of("sharpness"),
            ExactLootTableLibrary.compatibleEnchantmentIds2612(
                List.of("minecraft:aqua_affinity", "minecraft:sharpness"),
                "minecraft:golden_sword",
                true
            )
        );
    }

    @Test
    void randomLootTagExpansionPreservesVanillaOrder() {
        assertEquals(
            List.of(
                "sharpness",
                "smite",
                "bane_of_arthropods",
                "knockback",
                "fire_aspect",
                "looting",
                "sweeping_edge",
                "unbreaking",
                "vanishing_curse",
                "mending"
            ),
            ExactLootTableLibrary.compatibleEnchantmentIds2612(
                List.of("#minecraft:on_random_loot"),
                "minecraft:golden_sword",
                true
            )
        );
    }

    @Test
    void levelOneEnchantmentsDoNotConsumeAnApproximateLevelDraw() {
        long seed = 0x2612ACCL;

        Random exact = new Random(seed);
        exact.nextInt(1);
        long expectedState = exact.nextLong();

        Random oldApproximation = new Random(seed);
        oldApproximation.nextInt(1);
        oldApproximation.nextInt(5);
        long oldState = oldApproximation.nextLong();

        long actualState = ExactLootTableLibrary.enchantRandomlyRngProbe2612(
            List.of("minecraft:aqua_affinity"),
            "minecraft:diamond_helmet",
            true,
            seed
        );

        assertEquals(expectedState, actualState);
        assertNotEquals(oldState, actualState);
    }

    @Test
    void structureLootTablesRemainDeterministicAcrossHardSeedSet() {
        List<String> tables = List.of(
            "chests/ruined_portal",
            "chests/desert_pyramid",
            "chests/shipwreck_supply",
            "chests/trial_chambers/reward_rare",
            "chests/village/village_weaponsmith"
        );
        for (String table : tables) {
            for (long seed = 0; seed < 512; seed++) {
                assertEquals(
                    ExactLootTableLibrary.rollTable(table, seed),
                    ExactLootTableLibrary.rollTable(table, seed),
                    table + " diverged for loot seed " + seed
                );
            }
        }
    }

    @Test
    void missingEnchantmentMetadataFailsClosed() {
        assertThrows(
            IllegalStateException.class,
            () -> ExactLootTableLibrary.compatibleEnchantmentIds2612(
                List.of("minecraft:helixseed_missing_enchantment"),
                "minecraft:book",
                false
            )
        );
    }
}
