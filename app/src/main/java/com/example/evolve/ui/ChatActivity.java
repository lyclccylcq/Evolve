package com.example.evolve.ui;

import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.view.Menu;
import android.view.MenuItem;

import androidx.appcompat.app.AppCompatActivity;

import com.example.evolve.R;
import com.example.evolve.databinding.ActivityChatBinding;

/** 某次训练中的对话。 */
public class ChatActivity extends AppCompatActivity {
    private static final String EXTRA_THREAD = "thread";
    private static final String EXTRA_TITLE = "title";

    private ChatFragment chat;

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
        setSupportActionBar(b.toolbar);
        InsetsUtil.apply(b.root, null);
        setTitle(getIntent().getStringExtra(EXTRA_TITLE));
        b.toolbar.setNavigationIcon(R.drawable.ic_arrow_back);
        b.toolbar.setNavigationOnClickListener(v -> finish());

        if (savedInstanceState == null) {
            chat = ChatFragment.newInstance(getIntent().getStringExtra(EXTRA_THREAD));
            getSupportFragmentManager().beginTransaction().add(R.id.container, chat).commit();
        } else {
            chat = (ChatFragment) getSupportFragmentManager().findFragmentById(R.id.container);
        }
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        getMenuInflater().inflate(R.menu.chat_menu, menu);
        return true;
    }

    @Override
    public boolean onOptionsItemSelected(MenuItem item) {
        if (item.getItemId() == R.id.action_clear_chat) {
            chat.confirmClear();
            return true;
        }
        return super.onOptionsItemSelected(item);
    }
}
