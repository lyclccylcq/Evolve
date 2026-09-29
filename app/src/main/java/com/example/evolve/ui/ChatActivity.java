package com.example.evolve.ui;

import android.content.Context;
import android.content.Intent;
import android.os.Bundle;

import androidx.appcompat.app.AppCompatActivity;

import com.example.evolve.R;
import com.example.evolve.databinding.ActivityChatBinding;

/** 某次训练中的对话。 */
public class ChatActivity extends AppCompatActivity {
    private static final String EXTRA_THREAD = "thread";
    private static final String EXTRA_TITLE = "title";

    public static Intent intent(Context context, String thread, String title) {
        return new Intent(context, ChatActivity.class)
                .putExtra(EXTRA_THREAD, thread)
                .putExtra(EXTRA_TITLE, title);
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        ActivityChatBinding b = ActivityChatBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);

        if (savedInstanceState == null) {
            ChatFragment chat = ChatFragment.newInstance(
                    getIntent().getStringExtra(EXTRA_THREAD), getIntent().getStringExtra(EXTRA_TITLE));
            getSupportFragmentManager().beginTransaction().add(R.id.container, chat).commit();
        }
    }
}
