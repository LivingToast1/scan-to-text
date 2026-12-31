package local.scantotext;

import android.content.*;
import android.database.*;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.*;

/**
 * Lets the camera app write one photograph into this app's own folder, and the Perplexity app read
 * the files made for it. Nothing else is reachable.
 */
public class Photos extends ContentProvider {
    static File dir(Context c) {
        File d = new File(c.getFilesDir(), "photos");
        d.mkdirs();
        return d;
    }

    static Uri uri(String name) {
        return Uri.parse("content://local.scantotext.photos/" + name);
    }

    static File out(Context c) {
        return new File(c.getCacheDir(), "perplexity");
    }

    /** a file made for the Perplexity app, by its folder and name */
    static Uri uri(File f) {
        return new Uri.Builder()
                .scheme("content")
                .authority("local.scantotext.photos")
                .appendPath("out")
                .appendPath(f.getParentFile().getName())
                .appendPath(f.getName())
                .build();
    }

    static boolean given(Uri u) {
        return u.getPathSegments().size() == 3 && u.getPathSegments().get(0).equals("out");
    }

    File file(Uri u) throws FileNotFoundException {
        if (given(u)) {
            File top = out(getContext());
            File f = new File(new File(top, u.getPathSegments().get(1)), u.getLastPathSegment());
            try {
                if (f.getCanonicalPath().startsWith(top.getCanonicalPath() + "/") && f.isFile())
                    return f;
            } catch (IOException e) {
                /* not one of ours */
            }
            throw new FileNotFoundException();
        }
        String n = u.getLastPathSegment();
        if (n == null || !n.matches("photo_[0-9]+\\.jpg")) throw new FileNotFoundException();
        return new File(dir(getContext()), n);
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri u, String mode) throws FileNotFoundException {
        return ParcelFileDescriptor.open(
                file(u), ParcelFileDescriptor.parseMode(given(u) ? "r" : mode));
    }

    @Override
    public String getType(Uri u) {
        String n = String.valueOf(u.getLastPathSegment());
        return n.endsWith(".pdf")
                ? "application/pdf"
                : n.endsWith(".zip")
                        ? "application/zip"
                        : n.endsWith(".txt") || n.endsWith(".tsv") ? "text/plain" : "image/jpeg";
    }

    @Override
    public Cursor query(Uri u, String[] p, String s, String[] a, String o) {
        try {
            File f = file(u);
            MatrixCursor c =
                    new MatrixCursor(
                            new String[] {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE});
            c.addRow(new Object[] {f.getName(), f.length()});
            return c;
        } catch (FileNotFoundException e) {
            return null;
        }
    }

    @Override
    public Uri insert(Uri u, ContentValues v) {
        return null;
    }

    @Override
    public int delete(Uri u, String s, String[] a) {
        return 0;
    }

    @Override
    public int update(Uri u, ContentValues v, String s, String[] a) {
        return 0;
    }
}
