package com.example.evolve.ui;

import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;

import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.data.Stats;
import com.example.evolve.databinding.ItemHistoryBinding;

import java.util.ArrayList;
import java.util.Calendar;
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
        Calendar date = Format.parseDate(s.date);
        h.b.day.setText(String.valueOf(date.get(Calendar.DAY_OF_MONTH)));
        h.b.weekday.setText(Format.weekday(date));
        h.b.title.setText(s.title);
        String meta = s.exercises.size() + " 个动作 · " + Stats.doneSets(s) + " 组 · " + Format.volume(Stats.volume(s));
        if (s.calories != null) meta += " · " + Math.round(s.calories) + " kcal";
        h.b.meta.setText(meta);
        h.b.badge.setVisibility(s.isActive() ? View.VISIBLE : View.GONE);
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
