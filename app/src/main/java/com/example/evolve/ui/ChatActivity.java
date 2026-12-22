package com.example.evolve.ui;

import android.content.Context;
import android.content.Intent;
import android.os.Bundle;

import androidx.appcompat.app.AppCompatActivity;

import com.example.evolve.R;
import com.example.evolve.data.AccountScope;
import com.example.evolve.databinding.ActivityChatBinding;

/** 单次训练对话，或从计划模式明确发起的首次周计划请求。 */
public class ChatActivity extends AppCompatActivity {
    private static final String PLAN_ACCOUNT = "plan_account";
    private static final String EXTRA_THREAD = "thread";
    private static final String EXTRA_TITLE = "title";

    static Intent firstPlan(Context context) {
        return intent(context, ChatFragment.THREAD_COACH, "制定周计划")
                .putExtra(PLAN_ACCOUNT, AccountScope.forIntent(context));
    }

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
            String expected = getIntent().getStringExtra(PLAN_ACCOUNT);
            if (expected != null && !expected.equals(AccountScope.forIntent(this))) {
                finish();
                return;
            }
            getSupportFragmentManager().beginTransaction().add(R.id.container, chat).commitNow();
            if (expected != null) {
                getIntent().removeExtra(PLAN_ACCOUNT);
                chat.requestFirstPlan();
            }
        }
    }
}
