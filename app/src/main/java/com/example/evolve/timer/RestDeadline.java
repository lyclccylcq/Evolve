package com.example.evolve.timer;

/**
 * 一次组间休息的截止时间和代号（纯 Java，不依赖 Android，便于单元测试）。
 * 每开始 / 延长一次休息就换一个新代号；闹钟带着代号送达，代号对不上（休息被延长、跳过、换成新的休息）、
 * 已经提醒过、还没到点、手机重启过的一律不提醒。不可变：每个操作返回新状态，由 RestAlarm 持久化。
 */
final class RestDeadline {
    /** 整秒刷新和训练页不带代号，只认当前这一次休息 */
    static final long ANY = -1;

    /** 没有休息在等提醒时，开着防睡眠锁的最短 / 最长时间 */
    static final long LOCK_GRACE_MS = 10_000;
    static final long LOCK_MAX_MS = 30 * 60_000L;

    enum State { IDLE, ARMED, CONSUMED }

    enum Verdict { FIRE, EARLY, STALE, DUPLICATE }

    static final RestDeadline NONE = new RestDeadline(0, 0, "", -1, State.IDLE);

    final long generation;
    final long endAt;      // elapsedRealtime
    final String label;    // 下一组是什么，提醒里显示
    final int bootId;      // 开机次数，手机重启过就作废
    final State state;

    RestDeadline(long generation, long endAt, String label, int bootId, State state) {
        this.generation = generation;
        this.endAt = endAt;
        this.label = label == null ? "" : label;
        this.bootId = bootId;
        this.state = state;
    }

    /** 从存储恢复；读到的东西不完整就当没有休息，但保留代号，旧闹钟仍然对不上 */
    static RestDeadline fromStored(long generation, long endAt, String label, int bootId, String state) {
        State s;
        try {
            s = State.valueOf(state);
        } catch (RuntimeException e) {
            s = State.IDLE;
        }
        if (generation < 0) return NONE;
        return new RestDeadline(generation, endAt, label, bootId, s);
    }

    /** 开始 / 延长休息。截止时间没变（进程重建后再同步一次）就保持原来的代号，已经提醒过的也不会重来 */
    RestDeadline arm(long endAt, String label, int bootId) {
        if (state != State.IDLE && this.endAt == endAt && this.bootId == bootId) return this;
        return new RestDeadline(generation + 1, endAt, label, bootId, State.ARMED);
    }

    /**
     * 进程重建后恢复休息：截止时间相同但开机次数不同，说明是上次开机留下的，保持原样（不会再定闹钟）；
     * 其余情况同 arm。只有新开始的休息才绑定当前的开机次数
     */
    RestDeadline resume(long endAt, String label, int bootId) {
        if (this.endAt == endAt && this.bootId != bootId) return this;
        return arm(endAt, label, bootId);
    }

    /**
     * WorkoutTimer 能不能恢复保存的计时。开机次数都知道时必须相同（重启后 elapsedRealtime 从 0 重新走，
     * 只看保存时刻分不出重启过没有）；任一方不知道时，休息要会提醒，保守起见不恢复，正向计时照旧只看保存时刻
     */
    static boolean mayRestore(boolean rest, long savedAt, int savedBoot, long now, int currentBoot) {
        if (savedAt > now) return false;
        if (savedBoot >= 0 && currentBoot >= 0) return savedBoot == currentBoot;
        return !rest;
    }

    /** 跳过、切到正向计时等：还在等的休息作废 */
    RestDeadline cancel() {
        return state == State.ARMED ? new RestDeadline(generation + 1, endAt, label, bootId, State.IDLE) : this;
    }

    boolean armedOn(int bootId) {
        return state == State.ARMED && this.bootId == bootId;
    }

    /** token 是闹钟带来的代号，整秒刷新和训练页传 ANY */
    Verdict check(long token, long now, int bootId) {
        if (token != ANY && token != generation) return Verdict.STALE;
        if (this.bootId != bootId) return Verdict.STALE;
        if (state == State.CONSUMED) return Verdict.DUPLICATE;
        if (state != State.ARMED) return Verdict.STALE;
        if (now < endAt) return Verdict.EARLY;
        return Verdict.FIRE;
    }

    RestDeadline consumed() {
        return new RestDeadline(generation, endAt, label, bootId, State.CONSUMED);
    }

    /** 没有精确闹钟权限时防睡眠锁开多久：到点后再留一点余量，总时长有上限，不会一直开着 */
    static long countdownLockTimeout(long endAt, long now) {
        long remaining = Math.max(0, endAt - now);
        return Math.min(remaining + LOCK_GRACE_MS, LOCK_MAX_MS);
    }
}
