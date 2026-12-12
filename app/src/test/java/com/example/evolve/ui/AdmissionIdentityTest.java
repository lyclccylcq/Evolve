package com.example.evolve.ui;

import static org.junit.Assert.*;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.Test;

public class AdmissionIdentityTest {
    @Test public void persistsOneRandomIdentityAcrossNewCallsAndViews() {
        AtomicReference<String> saved = new AtomicReference<>();
        AtomicInteger writes = new AtomicInteger();
        String first = AdmissionIdentity.getOrCreate(saved::get, value -> { saved.set(value); writes.incrementAndGet(); return true; });
        assertTrue(AdmissionIdentity.valid(first));
        String reopened = AdmissionIdentity.getOrCreate(saved::get, value -> { fail("Must reuse persisted identity"); return false; });
        assertEquals(first, reopened);
        assertEquals(1, writes.get());
    }

    @Test public void storageFailureNeverReturnsAnUnpersistedIdentity() {
        AtomicReference<String> saved = new AtomicReference<>();
        try {
            AdmissionIdentity.getOrCreate(saved::get, value -> false);
            fail("A nonpersistent identity could reset the failure counter");
        } catch (IllegalStateException expected) { assertNull(saved.get()); }
        assertTrue(AdmissionIdentity.valid(AdmissionIdentity.getOrCreate(saved::get, value -> { saved.set(value); return true; })));
    }

    @Test public void corruptOrNonRandomIdentityIsReplacedAndSaved() {
        for (String invalid : new String[]{"", "corrupt", "00000000-0000-0000-0000-000000000000"}) {
            AtomicReference<String> saved = new AtomicReference<>(invalid);
            String value = AdmissionIdentity.getOrCreate(saved::get, next -> { saved.set(next); return true; });
            assertTrue(AdmissionIdentity.valid(value));
            assertNotEquals(invalid, value);
            assertEquals(value, saved.get());
        }
    }

    @Test public void concurrentRequestsReuseOnePersistedIdentity() throws Exception {
        AtomicReference<String> saved = new AtomicReference<>();
        AtomicInteger writes = new AtomicInteger();
        ExecutorService pool = Executors.newFixedThreadPool(5);
        try {
            List<Future<String>> values = new ArrayList<>();
            for (int index=0; index<20; index++) values.add(pool.submit(() -> AdmissionIdentity.getOrCreate(saved::get, value -> { saved.set(value); writes.incrementAndGet(); return true; })));
            HashSet<String> distinct = new HashSet<>();
            for (Future<String> future:values) distinct.add(future.get());
            assertEquals(1, distinct.size());
            assertEquals(1, writes.get());
        } finally { pool.shutdownNow(); }
    }
}
