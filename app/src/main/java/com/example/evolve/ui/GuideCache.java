package com.example.evolve.ui;

import com.example.evolve.data.Models;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;

/** Bounded memory cache of explicitly viewed guides, scoped to the current account. */
final class GuideCache {
    private final int capacity;
    private String account;
    private final Map<String, Models.ExerciseGuide> entries = new LinkedHashMap<>(16, 0.75f, true);

    GuideCache(int capacity) {
        if (capacity < 1) throw new IllegalArgumentException("capacity");
        this.capacity = capacity;
    }

    Models.ExerciseGuide get(String account, String name) {
        scope(account);
        return name == null ? null : entries.get(name);
    }

    void put(String account, String name, Models.ExerciseGuide guide) {
        scope(account);
        if (account == null || account.isEmpty() || name == null || name.trim().isEmpty() || guide == null) return;
        entries.put(name, guide);
        while (entries.size() > capacity) entries.remove(entries.keySet().iterator().next());
    }

    private void scope(String next) {
        if (!Objects.equals(account, next)) {
            entries.clear();
            account = next;
        }
    }
}
