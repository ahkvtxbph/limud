package il.org.limood.tv;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.provider.Settings;

/**
 * Turning the TV off with the remote only puts it in standby — it does not restart, so the boot
 * message never comes. This small service stays in the background and opens the board each time
 * the screen comes back on. The switch is "Display over other apps": without it the service stops
 * (and Android would not let it open the board anyway).
 */
public class WakeService extends Service {
    private static final String CHANNEL = "wake";
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable open = () -> {
        if (!allowed(this)) { stopSelf(); return; }
        if (MainActivity.inFront) return;
        try {
            startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } catch (Exception ignored) { }
    };
    private final BroadcastReceiver screen = new BroadcastReceiver() {
        @Override
        public void onReceive(Context c, Intent i) {
            if (Intent.ACTION_SCREEN_ON.equals(i.getAction())) openSoon(2500, 8000, 15000);
            else handler.removeCallbacks(open);
        }
    };

    /**
     * The TV puts up its own screen as it starts or wakes (the home screen, or the last input it was on),
     * sometimes several seconds later — so the board is opened a few times, each only if it is not already
     * in front.
     */
    private void openSoon(long... delays) {
        handler.removeCallbacks(open);
        for (long d : delays) handler.postDelayed(open, d);
    }

    /** Android 10+ opens an app by itself only with "Display over other apps". */
    static boolean allowed(Context c) {
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.Q || Settings.canDrawOverlays(c);
    }

    static void start(Context c) { start(c, false); }

    static void start(Context c, boolean boot) {
        if (!allowed(c)) return;
        try {
            Intent i = new Intent(c, WakeService.class).putExtra("boot", boot);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) c.startForegroundService(i);
            else c.startService(i);
        } catch (Exception ignored) { }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        IntentFilter f = new IntentFilter(Intent.ACTION_SCREEN_ON);
        f.addAction(Intent.ACTION_SCREEN_OFF);
        registerReceiver(screen, f);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        Notification n = notification();
        try {
            if (Build.VERSION.SDK_INT >= 34) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
            else startForeground(1, n);
        } catch (Exception e) { stopSelf(); return START_NOT_STICKY; }
        if (!allowed(this)) { stopSelf(); return START_NOT_STICKY; }
        if (intent != null && intent.getBooleanExtra("boot", false)) openSoon(3000, 10000, 20000, 35000);
        return START_STICKY;
    }

    private Notification notification() {
        Notification.Builder b;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationManager nm = getSystemService(NotificationManager.class);
            nm.createNotificationChannel(new NotificationChannel(CHANNEL, "פתיחה כשהטלוויזיה נדלקת",
                    NotificationManager.IMPORTANCE_MIN));
            b = new Notification.Builder(this, CHANNEL);
        } else {
            b = new Notification.Builder(this).setPriority(Notification.PRIORITY_MIN);
        }
        return b.setSmallIcon(getApplicationInfo().icon)
                .setContentTitle(getString(R.string.app_name))
                .setContentText("הלוח ייפתח כשהטלוויזיה נדלקת")
                .setOngoing(true)
                .build();
    }

    @Override
    public void onDestroy() {
        handler.removeCallbacks(open);
        try { unregisterReceiver(screen); } catch (Exception ignored) { }
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) { return null; }
}
