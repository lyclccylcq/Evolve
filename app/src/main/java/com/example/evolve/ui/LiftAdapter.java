package com.example.evolve.ui;

import android.view.LayoutInflater;
import android.view.ViewGroup;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;

import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ItemLiftBinding;

import java.util.ArrayList;
import java.util.List;

class LiftAdapter extends RecyclerView.Adapter<LiftAdapter.Holder> {
    interface Listener {
        void onClick(Models.Lift lift);
    }

    private final Listener listener;
    private List<Models.Lift> items = new ArrayList<>();

    LiftAdapter(Listener listener) {
        this.listener = listener;
    }

    void submit(List<Models.Lift> lifts) {
        items = lifts == null ? new ArrayList<>() : lifts;
        notifyDataSetChanged();
    }

    @NonNull
    @Override
    public Holder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        return new Holder(ItemLiftBinding.inflate(LayoutInflater.from(parent.getContext()), parent, false));
    }

    @Override
    public void onBindViewHolder(@NonNull Holder h, int position) {
        Models.Lift l = items.get(position);
        h.b.name.setText(l.exercise);
        StringBuilder detail = new StringBuilder();
        if (l.bestDate != null) {
            detail.append("最佳 ").append(Format.num(l.bestWeight)).append(" × ").append(l.bestReps)
                    .append(" · ").append(Format.monthDay(Format.parseDate(l.bestDate)));
        }
        if (l.manual1rm != null) {
            if (detail.length() > 0) detail.append(" · ");
            detail.append("手动录入 ").append(Format.num(l.manual1rm)).append(" kg");
        }
        if (!Format.isBlank(l.note)) detail.append(" · ").append(l.note);
        h.b.detail.setText(detail);
        h.b.value.setText(Spans.withUnit(Format.num(Math.round(l.oneRm * 2) / 2.0), "kg"));
        h.itemView.setOnClickListener(v -> listener.onClick(l));
    }

    @Override
    public int getItemCount() {
        return items.size();
    }

    static class Holder extends RecyclerView.ViewHolder {
        final ItemLiftBinding b;

        Holder(ItemLiftBinding b) {
            super(b.getRoot());
            this.b = b;
        }
    }
}
