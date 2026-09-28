package com.example.evolve.ui;

import android.view.LayoutInflater;
import android.view.ViewGroup;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;

import com.example.evolve.data.Models;
import com.example.evolve.databinding.ItemChatAiBinding;
import com.example.evolve.databinding.ItemChatUserBinding;

import java.util.ArrayList;
import java.util.List;

class ChatAdapter extends RecyclerView.Adapter<ChatAdapter.Holder> {
    private static final int USER = 0;
    private static final int AI = 1;

    private final List<Models.ChatMessage> items = new ArrayList<>();

    void setMessages(List<Models.ChatMessage> messages) {
        items.clear();
        if (messages != null) items.addAll(messages);
        notifyDataSetChanged();
    }

    void add(Models.ChatMessage message) {
        items.add(message);
        notifyItemInserted(items.size() - 1);
    }

    void removeLast() {
        if (items.isEmpty()) return;
        items.remove(items.size() - 1);
        notifyItemRemoved(items.size());
    }

    @Override
    public int getItemViewType(int position) {
        return "user".equals(items.get(position).role) ? USER : AI;
    }

    @NonNull
    @Override
    public Holder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        LayoutInflater inflater = LayoutInflater.from(parent.getContext());
        if (viewType == USER) {
            ItemChatUserBinding b = ItemChatUserBinding.inflate(inflater, parent, false);
            return new Holder(b.getRoot(), b.messageText);
        }
        ItemChatAiBinding b = ItemChatAiBinding.inflate(inflater, parent, false);
        return new Holder(b.getRoot(), b.messageText);
    }

    @Override
    public void onBindViewHolder(@NonNull Holder h, int position) {
        h.text.setText(items.get(position).content);
    }

    @Override
    public int getItemCount() {
        return items.size();
    }

    static class Holder extends RecyclerView.ViewHolder {
        final TextView text;

        Holder(android.view.View root, TextView text) {
            super(root);
            this.text = text;
        }
    }
}
