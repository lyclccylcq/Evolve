package com.example.evolve.data;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;

import org.junit.Test;

import okhttp3.Request;
import okio.Timeout;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class LatestRequestTest {
    private final LatestRequest read = new LatestRequest();
    private final List<String> events = new ArrayList<>();

    private <T> Callback<T> listen() {
        return new Callback<T>() {
            @Override public void onResponse(Call<T> call, Response<T> response) {
                events.add(String.valueOf(response.body()));
            }

            @Override public void onFailure(Call<T> call, Throwable error) {
                events.add(error.getMessage());
            }
        };
    }

    @Test public void switchingAwayAndBackRejectsBothOlderSuccessAndError() {
        Pending<String> first = new Pending<>();
        Pending<Integer> otherTab = new Pending<>();
        Pending<String> last = new Pending<>();
        read.enqueue(first, listen());
        read.enqueue(otherTab, listen());
        read.enqueue(last, listen());
        assertTrue(first.canceled && otherTab.canceled);
        first.succeed("old");
        assertTrue(events.isEmpty());
        last.succeed("current");
        otherTab.fail("stale");
        assertEquals(Collections.singletonList("current"), events);
        read.cancel();
        assertFalse(last.canceled);
    }

    @Test public void destroyedViewAndInterleavedCancellationCannotAffectRecreatedView() {
        Pending<String> old = new Pending<>();
        old.failWhenCanceled = true;
        read.enqueue(old, listen());
        read.cancel();
        read.cancel();
        Pending<String> next = new Pending<>();
        read.enqueue(next, listen());
        old.succeed("destroyed");
        next.fail("offline");
        assertEquals(Collections.singletonList("offline"), events);
        read.cancel();
        assertFalse(next.canceled);
    }

    @Test public void responseCanImmediatelyStartANewRead() {
        Pending<String> first = new Pending<>();
        Pending<String> second = new Pending<>();
        read.enqueue(first, new Callback<String>() {
            @Override public void onResponse(Call<String> call, Response<String> response) {
                read.enqueue(second, listen());
            }

            @Override public void onFailure(Call<String> call, Throwable error) {
                throw new AssertionError(error);
            }
        });
        first.succeed("initial");
        assertFalse(first.canceled);
        read.cancel();
        assertTrue(second.canceled);
    }

    @Test public void independentRegionsDoNotInterfere() {
        LatestRequest other = new LatestRequest();
        Pending<String> stats = new Pending<>();
        Pending<String> reports = new Pending<>();
        Pending<String> next = new Pending<>();
        read.enqueue(stats, listen());
        other.enqueue(reports, listen());
        read.enqueue(next, listen());
        assertFalse(reports.canceled);
        reports.succeed("reports");
        next.succeed("stats");
        assertEquals(Arrays.asList("reports", "stats"), events);
    }

    /** The transport may already have dispatched a response when cancel() runs. */
    private static final class Pending<T> implements Call<T> {
        Callback<T> callback;
        boolean canceled;
        boolean failWhenCanceled;

        void succeed(T value) { callback.onResponse(this, Response.success(value)); }
        void fail(String message) { callback.onFailure(this, new IOException(message)); }
        @Override public void enqueue(Callback<T> callback) { this.callback = callback; }
        @Override public void cancel() {
            canceled = true;
            if (failWhenCanceled) fail("canceled");
        }
        @Override public boolean isCanceled() { return canceled; }
        @Override public boolean isExecuted() { return callback != null; }
        @Override public Response<T> execute() { throw new UnsupportedOperationException(); }
        @Override public Call<T> clone() { return new Pending<>(); }
        @Override public Request request() { throw new UnsupportedOperationException(); }
        @Override public Timeout timeout() { return Timeout.NONE; }
    }
}
