package com.example.evolve;

import android.app.Application;

import androidx.appcompat.app.AppCompatDelegate;

import com.example.evolve.data.Prefs;
import com.example.evolve.ui.Updater;

public class EvolveApp extends Application {
    @Override
    public void onCreate() {
        super.onCreate();
        // 在任何页面创建前应用日间 / 夜间设置
        AppCompatDelegate.setDefaultNightMode(Prefs.nightMode(this));
        // 新版本装好后，删除之前下载的安装包
        Updater.cleanup(this);
    }
}
