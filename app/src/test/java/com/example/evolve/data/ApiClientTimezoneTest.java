package com.example.evolve.data;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

public class ApiClientTimezoneTest {
    @Test
    public void ianaNamesAreSent() {
        assertEquals("Australia/Sydney", ApiClient.ianaOrNull("Australia/Sydney"));
        assertEquals("America/Argentina/Buenos_Aires", ApiClient.ianaOrNull("America/Argentina/Buenos_Aires"));
        assertEquals("Etc/GMT+10", ApiClient.ianaOrNull("Etc/GMT+10"));
        assertEquals("UTC", ApiClient.ianaOrNull("UTC"));
    }

    @Test
    public void customOffsetsAreNotSent() {
        assertNull(ApiClient.ianaOrNull("GMT+10:00"));
        assertNull(ApiClient.ianaOrNull(""));
        assertNull(ApiClient.ianaOrNull(null));
    }
}
