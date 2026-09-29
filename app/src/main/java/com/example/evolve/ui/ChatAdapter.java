package com.example.evolve.ui;

import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.core.content.ContextCompat;
import androidx.recyclerview.widget.RecyclerView;

import com.example.evolve.R;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ItemChatAiBinding;
import com.example.evolve.databinding.ItemChatUserBinding;

import java.util.ArrayList;
import java.util.List;

class ChatAdapter extends RecyclerView.Adapter<ChatAdapter.Holder> {
    private static final int USER = 0;
    private static final int AI = 1;
    private static final String TYPING = "typing";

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

    /** 等待 AI 回复时，在末尾显示一条“正在思考”。 */
    void setTyping(boolean typing) {
        boolean showing = !items.isEmpty() && TYPING.equals(items.get(items.size() - 1).role);
        if (typing && !showing) add(new Models.ChatMessage(TYPING, "正在思考…"));
        if (!typing && showing) removeLast();
    }

    int messageCount() {
        int n = items.size();
        return n > 0 && TYPING.equals(items.get(n - 1).role) ? n - 1 : n;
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
        Models.ChatMessage m = items.get(position);
        boolean typing = TYPING.equals(m.role);
        h.text.setText("user".equals(m.role) || typing ? m.content
                : Markdown.render(m.content, (int) h.text.getPaint().measureText(Markdown.BULLET_PREFIX)));
        h.text.setTextColor(ContextCompat.getColor(h.itemView.getContext(), typing ? R.color.ink3 : R.color.ink));
    }

    @Override
    public int getItemCount() {
        return items.size();
    }

    static class Holder extends RecyclerView.ViewHolder {
        final TextView text;

        Holder(View root, TextView text) {
            super(root);
            this.text = text;
        }
    }
}
