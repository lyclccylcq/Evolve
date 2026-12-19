package com.example.evolve.data;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotEquals;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Base64;
import java.util.Locale;

import org.junit.Test;

public class AccountScopeTest {
    @Test public void restoresBothReleasedFormatsWithoutEmbeddingAccountData() throws Exception {
        String account = "https://fixture.invalid/训练\nfirst";
        byte[] old = MessageDigest.getInstance("SHA-256").digest(account.getBytes(StandardCharsets.UTF_8));
        StringBuilder hex = new StringBuilder();
        for (byte item : old) hex.append(String.format(Locale.US, "%02x", item & 255));
        assertEquals(Base64.getEncoder().encodeToString(old), AccountScope.intentValue(account));
        assertEquals(hex.toString(), AccountScope.forPhotoDraft(account));
        assertNotEquals(AccountScope.intentValue(account), AccountScope.intentValue(account + "2"));
        assertNotEquals(AccountScope.forPhotoDraft(account), AccountScope.forPhotoDraft(account + "2"));
    }
}
