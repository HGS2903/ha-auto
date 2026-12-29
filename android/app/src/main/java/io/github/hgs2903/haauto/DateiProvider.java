package io.github.hgs2903.haauto;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import android.webkit.MimeTypeMap;

import java.io.File;
import java.io.FileNotFoundException;

/** Gibt exportierte Dateien aus dem Cache zum Teilen frei (nur lesend, nur per erteilter Berechtigung). */
public class DateiProvider extends ContentProvider {

    private File datei(Uri u) throws FileNotFoundException {
        String name = u.getLastPathSegment();
        if (name == null || name.contains("/") || name.startsWith(".")) throw new FileNotFoundException();
        File f = new File(new File(getContext().getCacheDir(), "export"), name);
        if (!f.isFile()) throw new FileNotFoundException(name);
        return f;
    }

    @Override public boolean onCreate() { return true; }

    @Override
    public ParcelFileDescriptor openFile(Uri u, String modus) throws FileNotFoundException {
        return ParcelFileDescriptor.open(datei(u), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public String getType(Uri u) {
        String name = u.getLastPathSegment();
        String endung = name == null ? "" : MimeTypeMap.getFileExtensionFromUrl(name);
        String typ = MimeTypeMap.getSingleton().getMimeTypeFromExtension(endung);
        if ("ods".equals(endung)) typ = "application/vnd.oasis.opendocument.spreadsheet";
        return typ != null ? typ : "application/octet-stream";
    }

    @Override
    public Cursor query(Uri u, String[] spalten, String auswahl, String[] args, String sortierung) {
        try {
            File f = datei(u);
            MatrixCursor c = new MatrixCursor(new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE});
            c.addRow(new Object[]{f.getName(), f.length()});
            return c;
        } catch (FileNotFoundException e) {
            return null;
        }
    }

    @Override public Uri insert(Uri u, ContentValues w) { return null; }
    @Override public int delete(Uri u, String a, String[] b) { return 0; }
    @Override public int update(Uri u, ContentValues w, String a, String[] b) { return 0; }
}
