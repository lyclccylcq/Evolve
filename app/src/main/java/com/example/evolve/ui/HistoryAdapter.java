package com.example.evolve.ui;

import android.view.LayoutInflater;
import android.view.ViewGroup;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;

import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ItemHistoryBinding;

import java.util.ArrayList;
import java.util.List;

class HistoryAdapter extends RecyclerView.Adapter<HistoryAdapter.Holder> {
    interface Listener {
        void onClick(Models.Session session);

        void onLongPress(Models.Session session);
    }

    private final Listener listener;
    private List<Models.Session> items = new ArrayList<>();

    HistoryAdapter(Listener listener) {
        this.listener = listener;
    }

    void submit(List<Models.Session> sessions) {
        items = sessions == null ? new ArrayList<>() : sessions;
        notifyDataSetChanged();
    }

    @NonNull
    @Override
    public Holder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        return new Holder(ItemHistoryBinding.inflate(LayoutInflater.from(parent.getContext()), parent, false));
    }

    @Override
    public void onBindViewHolder(@NonNull Holder h, int position) {
        Models.Session s = items.get(position);
        double volume = 0;
        StringBuilder summary = new StringBuilder();
        for (Models.SessionExercise ex : s.exercises) {
            if (summary.length() > 0) summary.append('\n');
            summary.append(ex.name).append("：");
            if (ex.sets.isEmpty()) {
                summary.append("未做");
                continue;
            }
            for (int i = 0; i < ex.sets.size(); i++) {
                Models.SetLog set = ex.sets.get(i);
                if (i > 0) summary.append(", ");
                summary.append(Format.num(set.weight)).append("×").append(set.reps);
                volume += set.weight * set.reps;
            }
        }
        h.b.title.setText(s.title);
        h.b.subtitle.setText(Format.friendlyDate(s.date) + " · " + (s.isActive() ? "进行中" : "已完成")
                + " · 总容量 " + Format.num(volume) + " kg");
        h.b.summary.setText(summary.toString());
        h.itemView.setOnClickListener(v -> listener.onClick(s));
        h.itemView.setOnLongClickListener(v -> {
            listener.onLongPress(s);
            return true;
        });
    }

    @Override
    public int getItemCount() {
        return items.size();
    }

    static class Holder extends RecyclerView.ViewHolder {
        final ItemHistoryBinding b;

        Holder(ItemHistoryBinding b) {
            super(b.getRoot());
            this.b = b;
        }
    }
}
