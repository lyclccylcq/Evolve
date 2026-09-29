package com.example.evolve.ui;

import android.annotation.SuppressLint;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.view.LayoutInflater;
import android.view.ViewGroup;

import androidx.annotation.NonNull;
import androidx.core.content.ContextCompat;
import androidx.recyclerview.widget.GridLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import com.example.evolve.R;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ItemEquipmentBinding;
import com.example.evolve.databinding.ItemEquipmentHeaderBinding;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/** 器材网格：分类标题占满一行，下面是可勾选的图片卡片。 */
class EquipmentAdapter extends RecyclerView.Adapter<RecyclerView.ViewHolder> {
    static final int COLUMNS = 3;
    private static final int HEADER = 0;
    private static final int ITEM = 1;

    interface Listener {
        void onSelectionChanged(Set<String> selected);
    }

    private final Listener listener;
    /** 每一项要么是分类名（String），要么是器材 */
    private final List<Object> rows = new ArrayList<>();
    private final Set<String> selected = new HashSet<>();

    EquipmentAdapter(Listener listener) {
        this.listener = listener;
    }

    void submit(Models.Equipment equipment) {
        rows.clear();
        for (Models.EquipmentCategory c : equipment.categories) {
            rows.add(c.name);
            rows.addAll(c.items);
        }
        selected.clear();
        selected.addAll(equipment.selected);
        notifyDataSetChanged();
    }

    void setSelected(List<String> ids) {
        selected.clear();
        selected.addAll(ids);
        notifyDataSetChanged();
        listener.onSelectionChanged(selected);
    }

    Set<String> selected() {
        return selected;
    }

    GridLayoutManager.SpanSizeLookup spanSizeLookup() {
        return new GridLayoutManager.SpanSizeLookup() {
            @Override
            public int getSpanSize(int position) {
                return getItemViewType(position) == HEADER ? COLUMNS : 1;
            }
        };
    }

    @Override
    public int getItemViewType(int position) {
        return rows.get(position) instanceof String ? HEADER : ITEM;
    }

    @NonNull
    @Override
    public RecyclerView.ViewHolder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        LayoutInflater inflater = LayoutInflater.from(parent.getContext());
        if (viewType == HEADER) {
            return new HeaderHolder(ItemEquipmentHeaderBinding.inflate(inflater, parent, false));
        }
        return new ItemHolder(ItemEquipmentBinding.inflate(inflater, parent, false));
    }

    @Override
    public void onBindViewHolder(@NonNull RecyclerView.ViewHolder holder, int position) {
        Object row = rows.get(position);
        if (holder instanceof HeaderHolder) {
            ((HeaderHolder) holder).b.title.setText((String) row);
            return;
        }
        Models.EquipmentItem item = (Models.EquipmentItem) row;
        ItemEquipmentBinding b = ((ItemHolder) holder).b;
        Context ctx = b.getRoot().getContext();
        b.icon.setImageResource(iconFor(ctx, item.id));
        b.name.setText(item.name);
        bindState(b, ctx, selected.contains(item.id));
        b.getRoot().setOnClickListener(v -> {
            boolean now = !selected.contains(item.id);
            if (now) selected.add(item.id);
            else selected.remove(item.id);
            bindState(b, ctx, now);
            listener.onSelectionChanged(selected);
        });
    }

    private static void bindState(ItemEquipmentBinding b, Context ctx, boolean checked) {
        b.getRoot().setChecked(checked);
        int color = ContextCompat.getColor(ctx, checked ? R.color.primary : R.color.ink2);
        b.icon.setImageTintList(ColorStateList.valueOf(color));
        b.name.setTextColor(ContextCompat.getColor(ctx, checked ? R.color.ink : R.color.ink2));
        b.name.setTypeface(null, checked ? Typeface.BOLD : Typeface.NORMAL);
    }

    /** 图标文件名和器材 id 对应：eq_<id>.xml */
    @SuppressLint("DiscouragedApi")
    private static int iconFor(Context ctx, String id) {
        int res = ctx.getResources().getIdentifier("eq_" + id, "drawable", ctx.getPackageName());
        return res != 0 ? res : R.drawable.eq_dumbbell;
    }

    @Override
    public int getItemCount() {
        return rows.size();
    }

    static class HeaderHolder extends RecyclerView.ViewHolder {
        final ItemEquipmentHeaderBinding b;

        HeaderHolder(ItemEquipmentHeaderBinding b) {
            super(b.getRoot());
            this.b = b;
        }
    }

    static class ItemHolder extends RecyclerView.ViewHolder {
        final ItemEquipmentBinding b;

        ItemHolder(ItemEquipmentBinding b) {
            super(b.getRoot());
            this.b = b;
        }
    }
}
