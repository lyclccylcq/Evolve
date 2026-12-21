package com.example.evolve.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;

import org.junit.Test;

public class PixelAvatarsTest {
    @Test public void stableOrderAndFallbackOnlyReferenceBundledTiles() {
        String[] ids = {"tabby", "panda", "rabbit", "shiba", "wolf", "frog", "red_panda", "black_cat", "bear"};
        assertEquals(ids.length, PixelAvatars.count());
        assertEquals(3, PixelAvatars.COLUMNS);
        for (int i = 0; i < ids.length; i++) {
            assertEquals(ids[i], PixelAvatars.id(i));
            assertEquals(i, PixelAvatars.index(ids[i]));
            assertFalse(PixelAvatars.name(i).isEmpty());
        }
        assertEquals(0, PixelAvatars.index(null));
        assertEquals(0, PixelAvatars.index("file:///unknown.png"));
    }
}
