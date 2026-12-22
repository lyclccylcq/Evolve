package com.example.evolve.ui;

import org.junit.Test;

import static org.junit.Assert.*;

public class ChatProgressTest {
    @Test public void onlyRealStagesChangeTheTitleAndStepTime() {
        ChatProgress start = ChatProgress.start(50, false);
        assertEquals("正在联系教练", start.title);
        assertEquals("已等待 25 秒", start.elapsed(25050));
        ChatProgress waiting = start.next("model", 0, 0, 2050);
        assertEquals("正在等待教练回复", waiting.title);
        assertEquals("教练正在回复", waiting.next("answer", 0, 0, 24050).title);
        assertSame(waiting, waiting.next("model", 0, 0, 8050));
        assertEquals("本步 23 秒  ·  共等待 25 秒", waiting.elapsed(25050));
        ChatProgress validate = waiting.next("validate", 0, 0, 25050);
        assertEquals("正在校验方案", validate.title);
        assertEquals("本步 1 秒  ·  共等待 26 秒", validate.elapsed(26050));
        ChatProgress fix = validate.next("repair", 1, 2, 27050);
        assertTrue(fix.title.contains("1/2"));
        assertEquals("正在校验修正方案  ·  第 1/2 次", fix.next("validate_repair", 1, 2, 30050).title);
        assertEquals("正在自动修正  ·  第 2/2 次", fix.next("repair", 2, 2, 31050).title);
        assertTrue(fix.next("execute", 0, 0, 37050).title.contains("核对"));
    }

    @Test public void unrecognizedContentAndInvalidRoundsAreNotDisplayed() {
        ChatProgress step = ChatProgress.start(0, false);
        assertSame(step, step.next("private response", 0, 0, 1000));
        assertSame(step, step.next("repair", 0, 2, 2000));
        assertSame(step, step.next("validate_repair", 3, 2, 3000));
        assertSame(step, step.next("repair", 1, Integer.MAX_VALUE, 4000));
    }

    @Test public void photoAndReadOnlyStagesDoNotSuggestAWrittenChange() {
        ChatProgress step = ChatProgress.start(500, true);
        assertTrue(step.title.contains("准备照片"));
        assertEquals("正在给教练发送照片", step.sendingPhoto(900).title);
        assertEquals("教练正在分析照片", step.next("photo", 0, 0, 2000).title);
        for (String stage : new String[]{"prepare", "model", "answer", "lookup", "recheck", "history"}) {
            ChatProgress next = step.next(stage, 0, 0, 2100);
            assertNotSame(step, next);
            assertFalse(next.title.contains("修正"));
        }
    }
}
