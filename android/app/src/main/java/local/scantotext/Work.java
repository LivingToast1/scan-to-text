package local.scantotext;

import android.app.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.os.*;

/** A notice in the status bar that lets a long conversion go on when the window is not in front. */
public class Work extends Service {
    PowerManager.WakeLock lock;

    static Notification note(Context c, String ch, String title, String text, boolean going) {
        NotificationManager m = c.getSystemService(NotificationManager.class);
        m.createNotificationChannel(
                new NotificationChannel(
                        "work", "Work in progress", NotificationManager.IMPORTANCE_LOW));
        m.createNotificationChannel(
                new NotificationChannel(
                        "done", "Finished work", NotificationManager.IMPORTANCE_DEFAULT));
        return new Notification.Builder(c, ch)
                .setSmallIcon(R.drawable.small)
                .setContentTitle(title)
                .setContentText(text)
                .setOngoing(going)
                .setAutoCancel(!going)
                .setContentIntent(
                        PendingIntent.getActivity(
                                c, 0, new Intent(c, Main.class), PendingIntent.FLAG_IMMUTABLE))
                .build();
    }

    static void tell(Context c, String title, String text) {
        Notification n = note(c, "done", title, text, false);
        c.getSystemService(NotificationManager.class).notify(2, n);
    }

    @Override
    public int onStartCommand(Intent i, int f, int id) {
        String t = i == null ? "" : i.getStringExtra("text");
        Notification n = note(this, "work", "Scan to Text is working", t, true);
        if (Build.VERSION.SDK_INT >= 29)
            startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        else startForeground(1, n);
        if (lock == null) {
            lock =
                    getSystemService(PowerManager.class)
                            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "scantotext:work");
            lock.acquire(6 * 3600_000L);
        }
        return START_NOT_STICKY;
    }

    public void onTimeout(int id, int type) {
        stopSelf();
    } // Android ends such notices after six hours

    @Override
    public void onDestroy() {
        if (lock != null && lock.isHeld()) lock.release();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }
}
