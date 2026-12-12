package com.example.evolve.ui;

import java.util.UUID;
import java.util.function.Predicate;
import java.util.function.Supplier;

/** A stable invitation bucket, separate from account credentials. */
public final class AdmissionIdentity {
    private AdmissionIdentity() {}

    public static boolean valid(String value) {
        if (value == null) return false;
        try {
            UUID uuid = UUID.fromString(value);
            return uuid.version() == 4 && uuid.variant() == 2
                    && uuid.toString().equals(value);
        } catch (IllegalArgumentException ignored) {
            return false;
        }
    }

    public static synchronized String getOrCreate(Supplier<String> read, Predicate<String> persist) {
        String value = read.get();
        if (valid(value)) return value;
        String generated = UUID.randomUUID().toString();
        if (!persist.test(generated)) throw new IllegalStateException("无法保存加入验证信息，请检查存储空间后重试");
        return generated;
    }
}
