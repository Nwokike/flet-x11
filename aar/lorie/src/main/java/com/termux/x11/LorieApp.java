package com.termux.x11;

import static android.os.Build.VERSION.SDK_INT;
import static com.termux.x11.CmdEntryPoint.ACTION_START;
import static com.termux.x11.LoriePreferences.ACTION_PREFERENCES_CHANGED;

import android.annotation.SuppressLint;
import android.content.ContextWrapper;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.os.Build.VERSION_CODES;
import android.os.IBinder;
import android.os.RemoteException;
import android.preference.PreferenceManager;
import android.service.notification.StatusBarNotification;
import android.util.Log;
import android.util.Xml;
import android.view.Display;
import android.view.WindowManager;

import androidx.core.app.NotificationCompat;

import com.termux.x11.input.TouchInputHandler;

import org.xmlpull.v1.XmlPullParser;
import org.xmlpull.v1.XmlPullParserException;

import java.io.BufferedInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.lang.ref.WeakReference;
import java.util.HashMap;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

public class LorieApp extends ContextWrapper {
    private static LorieApp instance;

    /** The X11 state for this process, created lazily so the host Application
     * class is never replaced (the display runs in its own :x11 process). */
    public static synchronized LorieApp get(Context context) {
        if (instance == null) {
            instance = new LorieApp(context.getApplicationContext());
            instance.onCreate();
        }
        return instance;
    }

    private LorieApp(Context context) { super(context); }

    public static final int NOTIFICATION_ID = 7892;

    public final Prefs builtInPrefs = new Prefs();
    public final Prefs secondaryPrefs = new Prefs();
    public NotificationManager notificationManager;
    public final Map<String, IBinder> pendingConnections = new HashMap<>();

    private Notification baseNotification;

    private final SharedPreferences.OnSharedPreferenceChangeListener preferencesChangedListener = (__, key) -> {
        for (MainActivity activity : MainActivity.getInstances())
            activity.onPreferencesChanged(key);
    };

    @SuppressLint("ObsoleteSdkInt")
    private void onCreate() {
        // In the embedded :x11 process the package name is the host app's, so
        // its default SharedPreferences are the right store.
        Context prefsCtx = this;

        builtInPrefs.attach(prefsCtx, PreferenceManager.getDefaultSharedPreferences(prefsCtx));
        secondaryPrefs.attach(prefsCtx, prefsCtx.getSharedPreferences("secondary", Context.MODE_PRIVATE));

        notificationManager = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);

        builtInPrefs.get().registerOnSharedPreferenceChangeListener(preferencesChangedListener);
        secondaryPrefs.get().registerOnSharedPreferenceChangeListener(preferencesChangedListener);

        String channelId = getResources().getString(R.string.lorie_app_name);
        if (SDK_INT >= VERSION_CODES.O) {
            NotificationChannel channel = new NotificationChannel(channelId, channelId, NotificationManager.IMPORTANCE_HIGH);
            channel.setImportance(NotificationManager.IMPORTANCE_HIGH);
            channel.setLockscreenVisibility(Notification.VISIBILITY_SECRET);
            if (SDK_INT >= VERSION_CODES.Q)
                channel.setAllowBubbles(false);
            notificationManager.createNotificationChannel(channel);
        }

        // The parts of the notification that don't depend on preferences, built once and reused as a template.
        baseNotification = new NotificationCompat.Builder(this, channelId)
                .setContentTitle(getString(R.string.lorie_app_name))
                .setSmallIcon(R.drawable.ic_x11_icon)
                .setContentText(getResources().getText(R.string.lorie_notification_content_text))
                .setOngoing(true)
                .setPriority(Notification.PRIORITY_MAX)
                .setSilent(true)
                .setShowWhen(false)
                .setColor(0xFF607D8B)
                .build();
    }

    /** Picks builtInPrefs or secondaryPrefs depending on which display ctx's window is on. */
    public Prefs getPrefs(Context ctx) {
        boolean isSecondaryDisplay = ((WindowManager) ctx.getSystemService(WINDOW_SERVICE))
                .getDefaultDisplay().getDisplayId() != Display.DEFAULT_DISPLAY;
        return (isSecondaryDisplay && builtInPrefs.storeSecondaryDisplayPreferencesSeparately.get())
                ? secondaryPrefs : builtInPrefs;
    }

    /** Re-reads the preference files into this process's SharedPreferences.
     *  The host app edits the files directly and Android caches SharedPreferences
     *  per process, so a long-lived :x11 process would otherwise keep stale values.
     *  Returns true when any value changed. */
    public static boolean reloadFromDisk(Context context) {
        LorieApp app = get(context);
        File sharedPrefs = new File(context.getDataDir(), "shared_prefs");
        boolean changed = reloadFile(sharedPrefs, app.builtInPrefs.get(), context.getPackageName() + "_preferences");
        changed |= reloadFile(sharedPrefs, app.secondaryPrefs.get(), "secondary");
        return changed;
    }

    private static boolean reloadFile(File sharedPrefs, SharedPreferences prefs, String name) {
        File file = new File(sharedPrefs, name + ".xml");
        if (!file.isFile())
            return false;
        Map<String, Object> onDisk;
        try {
            onDisk = readPreferencesXml(file);
        } catch (Exception e) {
            Log.w("LorieApp", "could not read " + file, e);
            return false;
        }
        Map<String, ?> current = prefs.getAll();
        SharedPreferences.Editor editor = null;
        for (Map.Entry<String, Object> entry : onDisk.entrySet()) {
            String key = entry.getKey();
            Object value = entry.getValue();
            if (Objects.equals(current.get(key), value))
                continue;
            if (editor == null)
                editor = prefs.edit();
            if (value instanceof Boolean)
                editor.putBoolean(key, (Boolean) value);
            else if (value instanceof Integer)
                editor.putInt(key, (Integer) value);
            else if (value instanceof Long)
                editor.putLong(key, (Long) value);
            else if (value instanceof Float)
                editor.putFloat(key, (Float) value);
            else if (value instanceof String)
                editor.putString(key, (String) value);
            else if (value instanceof Set) {
                @SuppressWarnings("unchecked")
                Set<String> strings = (Set<String>) value;
                editor.putStringSet(key, strings);
            }
        }
        if (editor == null)
            return false;
        editor.commit();
        return true;
    }

    /** Same element types and Java types as the platform's SharedPreferences file format. */
    private static Map<String, Object> readPreferencesXml(File file)
            throws IOException, XmlPullParserException {
        Map<String, Object> result = new HashMap<>();
        try (InputStream in = new BufferedInputStream(new FileInputStream(file))) {
            XmlPullParser parser = Xml.newPullParser();
            parser.setInput(in, "UTF-8");
            for (int event = parser.getEventType(); event != XmlPullParser.END_DOCUMENT; event = parser.next()) {
                if (event != XmlPullParser.START_TAG)
                    continue;
                String name = parser.getAttributeValue(null, "name");
                if (name == null)
                    continue;
                switch (parser.getName()) {
                    case "int":
                        result.put(name, Integer.parseInt(parser.getAttributeValue(null, "value")));
                        break;
                    case "long":
                        result.put(name, Long.parseLong(parser.getAttributeValue(null, "value")));
                        break;
                    case "float":
                        result.put(name, Float.parseFloat(parser.getAttributeValue(null, "value")));
                        break;
                    case "boolean":
                        result.put(name, Boolean.parseBoolean(parser.getAttributeValue(null, "value")));
                        break;
                    case "string":
                        result.put(name, parser.nextText());
                        break;
                    case "set":
                        result.put(name, readStringSet(parser));
                        break;
                    default:
                        break;
                }
            }
        }
        return result;
    }

    private static Set<String> readStringSet(XmlPullParser parser)
            throws IOException, XmlPullParserException {
        Set<String> values = new java.util.LinkedHashSet<>();
        while (true) {
            int event = parser.next();
            if (event == XmlPullParser.END_DOCUMENT)
                break;
            if (event == XmlPullParser.END_TAG && "set".equals(parser.getName()))
                break;
            if (event == XmlPullParser.START_TAG && "string".equals(parser.getName()))
                values.add(parser.nextText());
        }
        return values;
    }

    public void onActivityResumed(MainActivity activity) {
        notificationManager.notify(NOTIFICATION_ID, buildNotification(activity));
    }

    public void onActivityPaused() {
        notificationManager.cancel(NOTIFICATION_ID);
    }

    void refreshNotificationIfShown() {
        MainActivity activity = MainActivity.getFocusedOrAnyInstance();
        if (activity == null)
            return;
        for (StatusBarNotification notification : notificationManager.getActiveNotifications())
            if (notification.getId() == NOTIFICATION_ID) {
                notificationManager.notify(NOTIFICATION_ID, buildNotification(activity));
                return;
            }
    }

    private Notification buildNotification(MainActivity activity) {
        NotificationCompat.Builder builder = new NotificationCompat.Builder(this, baseNotification).setSilent(true);
        return TouchInputHandler.setupNotification(activity, activity.prefs, builder).build();
    }

    public void onBroadcastReceive(Intent intent) {
        String action = intent.getAction();
        String extraTag = ACTION_START.equals(action) || MainActivity.ACTION_STOP.equals(action) || MainActivity.ACTION_CUSTOM.equals(action)
                ? intent.getStringExtra(CmdEntryPoint.EXTRA_DOCUMENT_TAG) : null;
        String tag = extraTag == null ? "" : extraTag;
        MainActivity activity = MainActivity.getInstance(tag);
        if (activity != null)
            activity.prefs = getPrefs(activity);

        switch (action == null ? "" : action) {
            case ACTION_START: {
                Bundle bundle = intent.getBundleExtra(null);
                IBinder binder = bundle == null ? null : bundle.getBinder(null);
                if (binder == null)
                    break;

                IBinder activeService = activity != null && activity.service != null ? activity.service.asBinder() : null;
                IBinder pendingConnection = pendingConnections.get(tag);
                boolean sameConnection = binder.equals(activeService) || binder.equals(pendingConnection);
                if (!sameConnection && ((activeService != null && activeService.isBinderAlive()) || (pendingConnection != null && pendingConnection.isBinderAlive()))) {
                    try {
                        ICmdEntryInterface.Stub.asInterface(binder).reportFatalError("Termux:X11 already has an active X server connection.");
                    } catch (RemoteException ignored) {}
                    break;
                }

                try {
                    if (!sameConnection) {
                        WeakReference<IBinder> binderRef = new WeakReference<>(binder);
                        binder.linkToDeath(() -> {
                            IBinder deadBinder = binderRef.get();
                            if (deadBinder != null)
                                MainActivity.handler.post(() -> onConnectionDied(tag, deadBinder));
                        }, 0);
                    }
                } catch (RemoteException ignored) {}

                if (activity != null) {
                    try {
                        Log.v("LorieApp", "Got new ACTION_START intent");
                        activity.connectToService(binder);
                    } catch (Exception e) {
                        Log.e("LorieApp", "Something went wrong while we extracted connection details from binder.", e);
                    }
                } else {
                    pendingConnections.put(tag, binder);
                }
                break;
            }
            case MainActivity.ACTION_STOP:
                if (activity != null)
                    activity.finishAffinity();
                break;
            case ACTION_PREFERENCES_CHANGED:
                for (MainActivity a : MainActivity.getInstances()) {
                    a.prefs = getPrefs(a);
                    a.onPreferencesChanged(intent.getStringExtra("key"));
                }
                break;
            case MainActivity.ACTION_CUSTOM:
                Log.d("ACTION_CUSTOM", "action " + intent.getStringExtra("what"));
                if (activity != null)
                    activity.mInputHandler.extractUserActionFromPreferences(activity.prefs, intent.getStringExtra("what")).accept(0, true);
                break;
        }

        if (activity == null && !ACTION_START.equals(action) && !ACTION_PREFERENCES_CHANGED.equals(action))
            Log.w("LorieApp", "Got " + action + " but no MainActivity instance in this process");
    }

    private void onConnectionDied(String tag, IBinder binder) {
        pendingConnections.remove(tag, binder);

        MainActivity activity = MainActivity.getInstance(tag);
        if (activity != null && activity.service != null && activity.service.asBinder() == binder)
            activity.disconnectService();
    }

    public static class Receiver extends BroadcastReceiver {
        @Override
        public void onReceive(Context context, Intent intent) {
            LorieApp.get(context).onBroadcastReceive(intent);
        }
    }
}
