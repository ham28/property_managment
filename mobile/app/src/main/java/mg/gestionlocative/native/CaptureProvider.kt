package mg.gestionlocative.native

import android.content.ContentProvider
import android.content.ContentValues
import android.content.Context
import android.database.MatrixCursor
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.provider.OpenableColumns
import java.io.File
import java.io.FileNotFoundException

internal fun mediaUri(context: Context, vararg segments: String): Uri =
    Uri.Builder().scheme("content").authority("${context.packageName}.photos").apply {
        segments.forEach { appendPath(it) }
    }.build()

class CaptureProvider : ContentProvider() {
    private fun file(uri: Uri): File {
        val segments = uri.pathSegments
        val path = when {
            segments.size == 2 && segments[0] == "captures" &&
                segments[1].matches(Regex("photo-[a-f0-9-]+\\.jpg")) -> segments
            segments.size == 3 && segments[0] == "pdf-exports" &&
                segments[1].matches(Regex("[a-f0-9-]+")) &&
                segments[2].endsWith(".pdf") && '/' !in segments[2] && '\\' !in segments[2] -> segments
            else -> throw FileNotFoundException()
        }
        val root = requireNotNull(context).cacheDir.canonicalFile
        val file = File(root, path.joinToString("/")).canonicalFile
        if (!file.path.startsWith(root.path + File.separator) || !file.isFile) throw FileNotFoundException()
        return file
    }

    override fun onCreate() = true

    override fun getType(uri: Uri) = if (uri.pathSegments.firstOrNull() == "pdf-exports")
        "application/pdf" else "image/jpeg"

    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor {
        if (getType(uri) == "application/pdf" && mode != "r") throw FileNotFoundException()
        return ParcelFileDescriptor.open(file(uri), ParcelFileDescriptor.parseMode(mode))
    }

    override fun query(uri: Uri, projection: Array<out String>?, selection: String?,
        selectionArgs: Array<out String>?, sortOrder: String?): MatrixCursor {
        val file = file(uri)
        val columns = projection ?: arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE)
        return MatrixCursor(columns).apply {
            addRow(columns.map {
                when (it) {
                    OpenableColumns.DISPLAY_NAME -> file.name
                    OpenableColumns.SIZE -> file.length()
                    else -> null
                }
            })
        }
    }

    override fun insert(uri: Uri, values: ContentValues?): Uri? = null
    override fun update(uri: Uri, values: ContentValues?, selection: String?, args: Array<out String>?) = 0
    override fun delete(uri: Uri, selection: String?, args: Array<out String>?) = 0
}
