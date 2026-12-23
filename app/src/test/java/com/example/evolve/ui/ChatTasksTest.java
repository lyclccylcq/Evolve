package com.example.evolve.ui;

import static org.junit.Assert.*;
import com.example.evolve.data.Models;
import java.util.Arrays;
import java.util.List;
import org.junit.Test;

public class ChatTasksTest {
    private Models.ChatTask task(String state) {
        Models.ChatTask t = new Models.ChatTask();
        t.state = state;
        t.message = "test";
        t.requestId = state;
        return t;
    }

    @Test public void waitingBeforeHistoryAndRecentFirst() {
        List<Models.ChatTask> items = Arrays.asList(task("done"), task("failed"), task("queued"), task("paused"));
        List<Models.ChatTask> sorted = ChatTasks.ordered(items);
        assertEquals(items.get(2), sorted.get(0));
        assertEquals(items.get(3), sorted.get(1));
        assertEquals(items.get(1), sorted.get(2));
        assertTrue(ChatTasks.retryable(items.get(1)));
        assertFalse(ChatTasks.retryable(task("interrupted")));
        assertFalse(ChatTasks.retryable(task("partial")));
        items.get(1).photo = true;
        assertFalse(ChatTasks.retryable(items.get(1)));
    }

    @Test public void stagesAndPositionsAreObservableWithoutTickRefresh() {
        Models.ChatTask t = task("queued");
        List<Models.ChatTask> list = Arrays.asList(t);
        t.position = 2;
        String before = ChatTasks.signature(list);
        assertTrue(ChatTasks.title(t).contains("第 2 位"));
        t.elapsedMs = 32000;
        assertEquals(before, ChatTasks.signature(list));
        t.state = "running";
        t.stage = "repair";
        t.attempt = 2;
        assertTrue(ChatTasks.title(t).contains("2/2"));
        assertNotEquals(before, ChatTasks.signature(list));
        assertTrue(ChatTasks.detail(t).contains("32 秒"));
    }
}
