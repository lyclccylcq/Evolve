package com.example.evolve.ui;

import android.view.LayoutInflater;
import android.view.ViewGroup;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;

import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ItemMealBinding;

import java.util.ArrayList;
import java.util.List;

class MealAdapter extends RecyclerView.Adapter<MealAdapter.Holder> {
    interface Listener {
        void onLongPress(Models.Meal meal);
    }

    private final Listener listener;
    private List<Models.Meal> items = new ArrayList<>();

    MealAdapter(Listener listener) {
        this.listener = listener;
    }

    void submit(List<Models.Meal> meals) {
        items = meals == null ? new ArrayList<>() : meals;
        notifyDataSetChanged();
    }

    @NonNull
    @Override
    public Holder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        return new Holder(ItemMealBinding.inflate(LayoutInflater.from(parent.getContext()), parent, false));
    }

    @Override
    public void onBindViewHolder(@NonNull Holder h, int position) {
        Models.Meal m = items.get(position);
        h.b.mealTitle.setText(m.meal + " · " + Format.num(m.calories) + " kcal");
        h.b.mealDesc.setText(m.description);
        h.b.mealMacros.setText("蛋白质 " + Format.num(m.proteinG) + "g · 碳水 " + Format.num(m.carbsG)
                + "g · 脂肪 " + Format.num(m.fatG) + "g");
        h.itemView.setOnLongClickListener(v -> {
            listener.onLongPress(m);
            return true;
        });
    }

    @Override
    public int getItemCount() {
        return items.size();
    }

    static class Holder extends RecyclerView.ViewHolder {
        final ItemMealBinding b;

        Holder(ItemMealBinding b) {
            super(b.getRoot());
            this.b = b;
        }
    }
}
