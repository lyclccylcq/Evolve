package com.example.evolve.timer;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertSame;
import static org.junit.Assert.assertTrue;

import com.example.evolve.timer.RestDeadline.State;
import com.example.evolve.timer.RestDeadline.Verdict;

import org.junit.Test;

public class RestDeadlineTest {
    private static final int BOOT = 7;

    @Test
    public void alarmAtDeadlineFiresOnceThenDuplicate() {
        RestDeadline d = RestDeadline.NONE.arm(90_000, "卧推 第 2 组", BOOT);
        assertEquals(State.ARMED, d.state);
        assertEquals(Verdict.FIRE, d.check(d.generation, 90_000, BOOT));

        RestDeadline done = d.consumed();
        assertEquals("卧推 第 2 组", done.label);
        assertEquals(Verdict.DUPLICATE, done.check(d.generation, 90_500, BOOT));
        // 整秒刷新 / 训练页晚到也不再提醒
        assertEquals(Verdict.DUPLICATE, done.check(RestDeadline.ANY, 91_000, BOOT));
    }

    @Test
    public void earlyEventIsRejectedWithoutConsuming() {
        RestDeadline d = RestDeadline.NONE.arm(60_000, "", BOOT);
        assertEquals(Verdict.EARLY, d.check(d.generation, 59_999, BOOT));
        assertEquals(Verdict.EARLY, d.check(RestDeadline.ANY, 10_000, BOOT));
        assertEquals(Verdict.FIRE, d.check(d.generation, 60_000, BOOT));
    }

    @Test
    public void extensionMakesOldAlarmStale() {
        RestDeadline first = RestDeadline.NONE.arm(60_000, "", BOOT);
        RestDeadline extended = first.arm(90_000, "", BOOT); // +30 秒
        assertTrue(extended.generation > first.generation);
        assertEquals(Verdict.STALE, extended.check(first.generation, 60_000, BOOT));
        assertEquals(Verdict.EARLY, extended.check(RestDeadline.ANY, 60_000, BOOT));
        assertEquals(Verdict.FIRE, extended.check(extended.generation, 90_000, BOOT));
    }

    @Test
    public void skipCancelsPendingAlarm() {
        RestDeadline d = RestDeadline.NONE.arm(60_000, "", BOOT);
        RestDeadline skipped = d.cancel();
        assertEquals(State.IDLE, skipped.state);
        assertEquals(Verdict.STALE, skipped.check(d.generation, 60_000, BOOT));
        assertEquals(Verdict.STALE, skipped.check(RestDeadline.ANY, 60_000, BOOT));
        assertFalse(skipped.armedOn(BOOT));
        // 再取消一次不变
        assertSame(skipped, skipped.cancel());
    }

    @Test
    public void cancelAfterConsumeKeepsDuplicateSuppressed() {
        RestDeadline d = RestDeadline.NONE.arm(60_000, "", BOOT);
        RestDeadline done = d.consumed().cancel(); // 休息结束后 WorkoutTimer 回到空闲会再同步一次
        assertEquals(State.CONSUMED, done.state);
        assertEquals(Verdict.DUPLICATE, done.check(d.generation, 61_000, BOOT));
    }

    @Test
    public void resyncWithSameDeadlineKeepsTokenAndDoesNotReArmConsumed() {
        RestDeadline d = RestDeadline.NONE.arm(60_000, "", BOOT);
        // 进程重建后 restore 用同样的截止时间再同步：代号不变，已经发出去的闹钟仍然有效
        assertSame(d, d.arm(60_000, "", BOOT));
        RestDeadline done = d.consumed();
        assertSame(done, done.arm(60_000, "", BOOT));
        assertFalse(done.armedOn(BOOT));
    }

    @Test
    public void switchingToStopwatchAndBackGetsFreshToken() {
        RestDeadline rest = RestDeadline.NONE.arm(60_000, "", BOOT);
        RestDeadline stopwatch = rest.cancel();
        RestDeadline again = stopwatch.arm(60_000, "", BOOT);
        assertTrue(again.generation > rest.generation);
        assertEquals(Verdict.STALE, again.check(rest.generation, 60_000, BOOT));
        assertEquals(Verdict.FIRE, again.check(again.generation, 60_000, BOOT));
    }

    @Test
    public void twoConsecutiveRestsEachFireOnce() {
        RestDeadline first = RestDeadline.NONE.arm(60_000, "第 2 组", BOOT);
        RestDeadline firstDone = first.consumed();
        RestDeadline second = firstDone.arm(200_000, "第 3 组", BOOT);
        assertEquals(State.ARMED, second.state);
        assertEquals(Verdict.STALE, second.check(first.generation, 200_000, BOOT));
        assertEquals(Verdict.FIRE, second.check(second.generation, 200_000, BOOT));
        assertEquals(Verdict.DUPLICATE, second.consumed().check(second.generation, 200_001, BOOT));
    }

    @Test
    public void alarmAndFallbackRaceOnlyFirstWins() {
        RestDeadline d = RestDeadline.NONE.arm(60_000, "", BOOT);
        assertEquals(Verdict.FIRE, d.check(RestDeadline.ANY, 60_100, BOOT));
        RestDeadline done = d.consumed();
        assertEquals(Verdict.DUPLICATE, done.check(d.generation, 60_200, BOOT));
    }

    @Test
    public void rebootInvalidatesDeadline() {
        RestDeadline d = RestDeadline.NONE.arm(60_000, "", BOOT);
        assertEquals(Verdict.STALE, d.check(d.generation, 60_000, BOOT + 1));
        assertEquals(Verdict.STALE, d.check(RestDeadline.ANY, 60_000, BOOT + 1));
        assertFalse(d.armedOn(BOOT + 1));
        // 重启后哪怕截止时间数值相同也要换新代号
        assertTrue(d.arm(60_000, "", BOOT + 1).generation > d.generation);
    }

    @Test
    public void restoreRejectsRestFromPreviousBootEvenWhenElapsedTimesOverlap() {
        // 开机 7 时 60 s 保存了一个到 180 s 结束的休息；重启（开机 8）后 90 s 打开 App
        long savedAt = 60_000;
        long now = 90_000;
        assertFalse(RestDeadline.mayRestore(true, savedAt, BOOT, now, BOOT + 1));
        assertTrue(RestDeadline.mayRestore(true, savedAt, BOOT, now, BOOT));
        // 正向计时也一样
        assertFalse(RestDeadline.mayRestore(false, savedAt, BOOT, now, BOOT + 1));
        assertTrue(RestDeadline.mayRestore(false, savedAt, BOOT, now, BOOT));
    }

    @Test
    public void restoreWithUnknownBootIsConservativeForRest() {
        // 旧版本保存的没有开机次数，或者系统读不到
        assertFalse(RestDeadline.mayRestore(true, 60_000, -1, 90_000, BOOT));
        assertFalse(RestDeadline.mayRestore(true, 60_000, BOOT, 90_000, -1));
        assertTrue(RestDeadline.mayRestore(false, 60_000, -1, 90_000, BOOT));
        // 保存时刻在现在之后：一定重启过
        assertFalse(RestDeadline.mayRestore(false, 120_000, -1, 90_000, BOOT));
        assertFalse(RestDeadline.mayRestore(true, 120_000, BOOT, 90_000, BOOT));
    }

    @Test
    public void resumeKeepsPreviousBootDeadlineUnbound() {
        RestDeadline old = RestDeadline.NONE.arm(180_000, "", BOOT);
        RestDeadline resumed = old.resume(180_000, "", BOOT + 1);
        assertSame(old, resumed);
        assertFalse(resumed.armedOn(BOOT + 1));
        assertEquals(Verdict.STALE, resumed.check(old.generation, 180_000, BOOT + 1));
        assertEquals(Verdict.STALE, resumed.check(RestDeadline.ANY, 180_000, BOOT + 1));
    }

    @Test
    public void resumeOnSameBootKeepsTokenAndNewRestBindsCurrentBoot() {
        RestDeadline d = RestDeadline.NONE.arm(180_000, "", BOOT);
        assertSame(d, d.resume(180_000, "", BOOT));
        // 重启后用户新开始的休息：新代号，绑定当前开机次数
        RestDeadline fresh = d.arm(30_000, "", BOOT + 1);
        assertTrue(fresh.generation > d.generation);
        assertTrue(fresh.armedOn(BOOT + 1));
        assertEquals(Verdict.FIRE, fresh.check(fresh.generation, 30_000, BOOT + 1));
    }

    @Test
    public void restoredStateRoundTripsAndRejectsGarbage() {
        RestDeadline d = RestDeadline.NONE.arm(60_000, "深蹲", BOOT);
        RestDeadline back = RestDeadline.fromStored(d.generation, d.endAt, d.label, d.bootId, d.state.name());
        assertEquals(Verdict.FIRE, back.check(d.generation, 60_000, BOOT));
        assertEquals("深蹲", back.label);

        RestDeadline broken = RestDeadline.fromStored(d.generation, d.endAt, null, d.bootId, "???");
        assertEquals(State.IDLE, broken.state);
        assertEquals("", broken.label);
        assertEquals(Verdict.STALE, broken.check(d.generation, 60_000, BOOT));
        // 换新休息后代号仍然比之前的大
        assertTrue(broken.arm(70_000, "", BOOT).generation > d.generation);

        assertSame(RestDeadline.NONE, RestDeadline.fromStored(-5, 0, "", BOOT, "ARMED"));
    }

    @Test
    public void countdownLockTimeoutIsBounded() {
        assertEquals(RestDeadline.LOCK_GRACE_MS, RestDeadline.countdownLockTimeout(1000, 5000));
        assertEquals(90_000 + RestDeadline.LOCK_GRACE_MS, RestDeadline.countdownLockTimeout(100_000, 10_000));
        assertEquals(RestDeadline.LOCK_MAX_MS, RestDeadline.countdownLockTimeout(Long.MAX_VALUE / 2, 0));
    }

    @Test
    public void countdownLockOutlastsDeadlineSoTickCanDeliverWhenAlarmIsDeferred() {
        long now = 10_000;
        for (long rest : new long[]{30_000, 90_000, 180_000, 600_000}) {
            assertTrue(now + RestDeadline.countdownLockTimeout(now + rest, now) > now + rest);
        }
    }

    @Test
    public void alarmClockKeepsRemainingDurationWhenWallClockChanges() {
        long deadline = 130_000;
        long elapsed = 10_000;
        long wall = 1_800_000_000_000L;
        assertEquals(wall + 120_000, RestDeadline.alarmClockTime(deadline, elapsed, wall));
        assertEquals(wall + 3_600_000 + 90_000,
                RestDeadline.alarmClockTime(deadline, elapsed + 30_000, wall + 3_600_000));
        assertEquals(wall - 3_600_000 + 90_000,
                RestDeadline.alarmClockTime(deadline, elapsed + 30_000, wall - 3_600_000));
        assertEquals(wall, RestDeadline.alarmClockTime(deadline, deadline + 1, wall));
    }

    @Test
    public void describeDeliverySeparatesOnTimeFromLate() {
        assertEquals("闹钟送达，准时", RestDeadline.describeDelivery(true, 120));
        // 到点前就送达不会发生，万一时钟有偏差也不算晚
        assertEquals("闹钟送达，准时", RestDeadline.describeDelivery(true, -50));
        assertEquals("闹钟送达，准时", RestDeadline.describeDelivery(true, RestDeadline.ON_TIME_MS - 1));
        assertEquals("闹钟送达，晚了 2 秒", RestDeadline.describeDelivery(true, RestDeadline.ON_TIME_MS));
        assertEquals("计时服务或训练页送达，晚了 59 秒", RestDeadline.describeDelivery(false, 59_999));
        // 不精确闹钟的典型表现：90 秒的休息被推迟 67 秒
        assertEquals("闹钟送达，晚了 1 分 7 秒", RestDeadline.describeDelivery(true, 67_500));
    }

    @Test
    public void exactAlarmAccessIsUserControlledOnlyWhereSystemLetsUserChangeIt() {
        // Android 12 以前没有这个权限
        assertFalse(RestDeadline.exactAlarmUserControlled(30, true));
        // Android 12 用 SCHEDULE_EXACT_ALARM：允许或关掉都能去改
        assertTrue(RestDeadline.exactAlarmUserControlled(31, true));
        assertTrue(RestDeadline.exactAlarmUserControlled(32, false));
        // Android 13 起 USE_EXACT_ALARM 安装时授予，系统授权页没有 Evolve
        assertFalse(RestDeadline.exactAlarmUserControlled(33, true));
        assertFalse(RestDeadline.exactAlarmUserControlled(36, true));
        // 系统没认这个权限时才带用户去看看
        assertTrue(RestDeadline.exactAlarmUserControlled(36, false));
    }
}
