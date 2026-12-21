package com.example.evolve.ui;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;

public class DisplayNameTest {
    @Test public void trimsOuterSpacesButPreservesTheName() {
        assertEquals("小 风", DisplayName.trim(" \t　小 风　\u00a0"));
        assertNull(DisplayName.error("主用户"));
        assertNull(DisplayName.error("小风 🏃‍♀️"));
    }

    @Test public void countsSupplementaryCharactersOnce() {
        String twenty = "🏋🏋🏋🏋🏋🏋🏋🏋🏋🏋🏋🏋🏋🏋🏋🏋🏋🏋🏋🏋";
        assertNull(DisplayName.error(twenty));
        assertNotNull(DisplayName.error(twenty + "A"));
    }

    @Test public void rejectsBlankInvisibleMultilineAndBidiOverrides() {
        for (String raw : new String[]{"　 ", "\u200d", "\u200b", "a\nb", "a\u202eb", "\ufe0f"}) {
            assertNotNull(DisplayName.error(DisplayName.trim(raw)));
        }
    }
}
