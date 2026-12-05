package com.example.evolve.timer;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

import org.junit.BeforeClass;
import org.junit.Test;
import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.NodeList;

import java.io.File;
import java.util.HashSet;
import java.util.Set;

import javax.xml.parsers.DocumentBuilderFactory;

/**
 * 锁屏提醒靠这几条声明。1.14 只声明了 SCHEDULE_EXACT_ALARM，Android 14 起默认不授予，
 * 用户不去系统设置里打开就一直走不精确的闹钟，锁屏时提醒晚到。这里防止声明被改回去。
 */
public class RestAlarmManifestTest {
    private static final String ANDROID_NS = "http://schemas.android.com/apk/res/android";
    private static Document manifest;

    @BeforeClass
    public static void load() throws Exception {
        // Gradle 跑单元测试时工作目录是 app/，从仓库根目录跑时要多一层
        File file = new File("src/main/AndroidManifest.xml");
        if (!file.exists()) file = new File("app/src/main/AndroidManifest.xml");
        DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
        factory.setNamespaceAware(true);
        manifest = factory.newDocumentBuilder().parse(file);
    }

    private static Element named(String tag, String name) {
        NodeList nodes = manifest.getElementsByTagName(tag);
        for (int i = 0; i < nodes.getLength(); i++) {
            Element e = (Element) nodes.item(i);
            if (name.equals(e.getAttributeNS(ANDROID_NS, "name"))) return e;
        }
        return null;
    }

    private static Element permission(String name) {
        return named("uses-permission", "android.permission." + name);
    }

    @Test
    public void useExactAlarmIsDeclaredForEveryVersionSoExactAlarmsWorkByDefault() {
        Element use = permission("USE_EXACT_ALARM");
        assertNotNull("Android 13 起精确闹钟靠 USE_EXACT_ALARM，不能去掉", use);
        assertEquals("USE_EXACT_ALARM 不能限制版本", "", use.getAttributeNS(ANDROID_NS, "maxSdkVersion"));
    }

    @Test
    public void scheduleExactAlarmStaysForAndroid12Only() {
        Element schedule = permission("SCHEDULE_EXACT_ALARM");
        assertNotNull("Android 12 不认 USE_EXACT_ALARM，还要 SCHEDULE_EXACT_ALARM", schedule);
        assertEquals("32", schedule.getAttributeNS(ANDROID_NS, "maxSdkVersion"));
    }

    @Test
    public void wakeLockAndVibrateAreDeclared() {
        assertNotNull(permission("WAKE_LOCK"));
        assertNotNull(permission("VIBRATE"));
    }

    @Test
    public void alarmReceiverIsDeclaredInManifestAndNotExported() {
        // 必须在清单里声明：系统只为清单声明的接收器把冻结 / 缓存的进程拉起来，动态注册的广播会排队
        Element receiver = named("receiver", ".timer.RestAlarmReceiver");
        assertNotNull(receiver);
        assertEquals("false", receiver.getAttributeNS(ANDROID_NS, "exported"));
        NodeList actions = receiver.getElementsByTagName("action");
        Set<String> names = new HashSet<>();
        for (int i = 0; i < actions.getLength(); i++) {
            names.add(((Element) actions.item(i)).getAttributeNS(ANDROID_NS, "name"));
        }
        assertEquals("只监听系统改时与本应用升级，休息到点使用显式 PendingIntent", 2, actions.getLength());
        assertTrue(names.contains("android.intent.action.TIME_SET"));
        assertTrue(names.contains("android.intent.action.MY_PACKAGE_REPLACED"));
    }
}
