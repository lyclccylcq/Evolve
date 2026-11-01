package com.example.evolve.ui;

import android.view.LayoutInflater;
import android.view.ViewGroup;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;

import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ItemStrengthBinding;

import java.util.ArrayList;
import java.util.List;

class StrengthAdapter extends RecyclerView.Adapter<StrengthAdapter.Holder> {
    interface Listener {
        void onClick(Models.Strength item);
    }

    private final Listener listener;
    private List<Models.Strength> items = new ArrayList<>();

    StrengthAdapter(Listener listener) {
        this.listener = listener;
    }

    void submit(List<Models.Strength> list) {
        items = list == null ? new ArrayList<>() : list;
        notifyDataSetChanged();
    }

    @NonNull
    @Override
    public Holder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        return new Holder(ItemStrengthBinding.inflate(LayoutInflater.from(parent.getContext()), parent, false));
    }

    @Override
    public void onBindViewHolder(@NonNull Holder h, int position) {
        Models.Strength s = items.get(position);
        h.b.name.setText(s.exercise);
        h.b.value.setText(s.weight > 0 ? Spans.withUnit(Format.num(s.weight), "kg") : "自重");
        h.b.reps.setText("× " + s.reps + " 次");

        StringBuilder detail = new StringBuilder(Format.monthDay(Format.parseDate(s.date)));
        detail.append("manual".equals(s.source) ? " · 手动录入" : " · 训练更新");
        if (s.prevWeight != null && s.prevReps != null) {
            detail.append(" · ").append(change(s));
        }
        if (s.best1rm > 0) detail.append(" · 1RM ").append(Format.num(Math.round(s.best1rm))).append(" kg");
        if (s.lastSets != null && !s.lastSets.isEmpty()) {
            detail.append("\n最近一次：").append(sets(s.lastSets));
        }
        if (s.nextTarget != null) {
            detail.append("\n下次 ").append(Format.weight(s.nextTarget.weight))
                    .append("（原来 ").append(Format.weight(s.nextTarget.previousWeight)).append("，按实际记录自动加重）");
        }
        h.b.detail.setText(detail);
        h.itemView.setOnClickListener(v -> listener.onClick(s));
    }

    /** 每组实际表现：60×8 · 60×8 · 60×7 RPE8 */
    private static String sets(List<Models.SetLog> sets) {
        StringBuilder sb = new StringBuilder();
        for (Models.SetLog set : sets) {
            if (sb.length() > 0) sb.append(" · ");
            sb.append(Format.num(set.weight)).append("×").append(set.reps);
            if (set.rpe != null) sb.append(" RPE").append(Format.num(set.rpe));
        }
        return sb.toString();
    }

    /** 和上次比：重量变了显示重量差，重量没变显示次数差 */
    private static String change(Models.Strength s) {
        double dw = s.weight - s.prevWeight;
        if (Math.abs(dw) > 0.01) return (dw > 0 ? "↑ " : "↓ ") + Format.num(Math.abs(dw)) + " kg";
        int dr = s.reps - s.prevReps;
        if (dr != 0) return (dr > 0 ? "↑ " : "↓ ") + Math.abs(dr) + " 次";
        return "持平";
    }

    @Override
    public int getItemCount() {
        return items.size();
    }

    static class Holder extends RecyclerView.ViewHolder {
        final ItemStrengthBinding b;

        Holder(ItemStrengthBinding b) {
            super(b.getRoot());
            this.b = b;
        }
    }
}
