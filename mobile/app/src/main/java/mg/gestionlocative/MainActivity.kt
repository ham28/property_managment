package mg.gestionlocative

import android.app.Activity
import android.content.Intent
import android.graphics.Bitmap
import android.net.ConnectivityManager
import android.net.Network
import android.net.Uri
import android.os.Bundle
import android.util.Log
import android.widget.Toast
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.platform.ComposeView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.setViewTreeLifecycleOwner
import androidx.savedstate.SavedStateRegistryController
import androidx.savedstate.SavedStateRegistryOwner
import androidx.savedstate.setViewTreeSavedStateRegistryOwner
import java.io.File
import mg.gestionlocative.core.Http
import mg.gestionlocative.sdui.Application
import mg.gestionlocative.sdui.RentalTheme

class MainActivity : Activity(), LifecycleOwner, SavedStateRegistryOwner {
    override val lifecycle = LifecycleRegistry(this)
    private val savedState = SavedStateRegistryController.create(this)
    override val savedStateRegistry
        get() = savedState.savedStateRegistry
    internal var handleBack: (() -> Boolean)? = null
    private val photoListeners = mutableMapOf<String, (PhotoResult) -> Unit>()
    private var picker: String? = null
    private var cameraFile: String? = null
    private var cameraOutput: Uri? = null
    private var photoResult: PhotoResult? = null
    private var pdfExport: String? = null

    internal data class PhotoResult(
            val accepted: Boolean,
            val file: String?,
            val uri: Uri?,
            val thumbnail: String? = null
    )
    private val wake = mutableIntStateOf(0)
    private val signal = mutableIntStateOf(0)
    private val online = mutableStateOf(true)
    private val connectivity by lazy { getSystemService(ConnectivityManager::class.java) }
    private val callback =
            object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) {
                    runOnUiThread {
                        signal.intValue++
                        online.value = true
                    }
                }

                override fun onLost(network: Network) {
                    runOnUiThread { online.value = false }
                }
            }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        savedState.performRestore(savedInstanceState)
        picker = savedInstanceState?.getString("sélecteur")
        cameraFile = savedInstanceState?.getString("photo")
        cameraOutput = savedInstanceState?.getString("sortiePhoto")?.let(Uri::parse)
        pdfExport = savedInstanceState?.getString("exportPdf")
        if (BuildConfig.DEBUG && picker != null) {
            Log.d(
                    "CaptureLocative",
                    "Recréation : sortie conservée=${cameraOutput != null}, fichier=${cameraFile != null}"
            )
        }
        if (savedInstanceState?.containsKey("accepté") == true) {
            val uri = savedInstanceState.getString("uri")?.let(Uri::parse)
            photoResult =
                    PhotoResult(
                            savedInstanceState.getBoolean("accepté"),
                            cameraFile,
                            uri,
                            savedInstanceState.getString("miniature")
                    )
        }
        lifecycle.handleLifecycleEvent(Lifecycle.Event.ON_CREATE)
        val http = Http(applicationContext)
        val view =
                ComposeView(this).apply {
                    id = R.id.contenu
                    setViewTreeLifecycleOwner(this@MainActivity)
                    setViewTreeSavedStateRegistryOwner(this@MainActivity)
                    setContent {
                        RentalTheme {
                            Application(http, wake.intValue, signal.intValue, online.value)
                        }
                    }
                }
        setContentView(view)
        online.value = connectivity.activeNetwork != null
        connectivity.registerDefaultNetworkCallback(callback)
    }

    override fun onStart() {
        super.onStart()
        lifecycle.handleLifecycleEvent(Lifecycle.Event.ON_START)
    }

    override fun onResume() {
        super.onResume()
        lifecycle.handleLifecycleEvent(Lifecycle.Event.ON_RESUME)
        wake.intValue++
    }

    override fun onPause() {
        lifecycle.handleLifecycleEvent(Lifecycle.Event.ON_PAUSE)
        super.onPause()
    }

    override fun onStop() {
        lifecycle.handleLifecycleEvent(Lifecycle.Event.ON_STOP)
        super.onStop()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        savedState.performSave(outState)
        outState.putString("sélecteur", picker)
        outState.putString("photo", cameraFile)
        outState.putString("sortiePhoto", cameraOutput?.toString())
        outState.putString("exportPdf", pdfExport)
        photoResult?.let {
            outState.putBoolean("accepté", it.accepted)
            outState.putString("uri", it.uri?.toString())
            outState.putString("miniature", it.thumbnail)
        }
    }

    internal fun listenForPhoto(id: String, listener: (PhotoResult) -> Unit) {
        photoListeners[id] = listener
        deliverPhoto()
    }

    internal fun stopListeningForPhoto(id: String) {
        photoListeners.remove(id)
    }

    private fun deliverPhoto() {
        val result = photoResult ?: return
        val listener = photoListeners[picker] ?: return
        picker = null
        cameraFile = null
        cameraOutput = null
        photoResult = null
        listener(result)
    }

    @Suppress("DEPRECATION")
    internal fun pickPhoto(id: String, intent: Intent, file: String? = null, output: Uri? = null) {
        picker = id
        cameraFile = file
        cameraOutput = output
        photoResult = null
        try {
            startActivityForResult(intent, if (output == null) 31 else 33)
        } catch (failure: RuntimeException) {
            picker = null
            cameraFile = null
            cameraOutput = null
            throw failure
        }
    }

    @Suppress("DEPRECATION")
    internal fun createPdfDocument(file: File) {
        check(pdfExport == null)
        pdfExport = file.absolutePath
        try {
            startActivityForResult(
                    Intent(Intent.ACTION_CREATE_DOCUMENT)
                            .addCategory(Intent.CATEGORY_OPENABLE)
                            .setType("application/pdf")
                            .putExtra(Intent.EXTRA_TITLE, file.name),
                    32
            )
        } catch (failure: RuntimeException) {
            pdfExport = null
            throw failure
        }
    }

    @Deprecated("Navigation arrière pour Android 7 et versions suivantes.")
    override fun onBackPressed() {
        if (handleBack?.invoke() != true) super.onBackPressed()
    }

    @Deprecated("Résultat des sélecteurs Android.")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == 31 || requestCode == 33) {
            val returned =
                    data?.data ?: data?.clipData?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.uri
            val file = cameraFile?.let(::File)
            val bytes = file?.length() ?: 0
            val thumbnail =
                    if (resultCode == RESULT_OK && bytes == 0L) {
                        @Suppress("DEPRECATION")
                        val bitmap =
                                runCatching { data?.extras?.get("data") as? Bitmap }.getOrNull()
                        bitmap?.let {
                            runCatching {
                                        val output =
                                                File.createTempFile("retour-", ".jpg", cacheDir)
                                        output.outputStream().use { stream ->
                                            check(
                                                    it.compress(
                                                            Bitmap.CompressFormat.JPEG,
                                                            90,
                                                            stream
                                                    )
                                            )
                                        }
                                        output.absolutePath
                                    }
                                    .getOrNull()
                        }
                    } else null
            if (BuildConfig.DEBUG && requestCode == 33) {
                Log.d(
                        "CaptureLocative",
                        "Résultat=$resultCode, sortie conservée=${cameraOutput != null}, " +
                                "sélecteur conservé=${picker != null}, octets=$bytes, URI retournée=${returned != null}, " +
                                "miniature=${thumbnail != null}"
                )
            }
            cameraOutput?.let {
                revokeUriPermission(
                        it,
                        Intent.FLAG_GRANT_READ_URI_PERMISSION or
                                Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                )
            }
            photoResult = PhotoResult(resultCode == RESULT_OK, cameraFile, returned, thumbnail)
            deliverPhoto()
        } else if (requestCode == 32) {
            val file = pdfExport?.let(::File) ?: return
            pdfExport = null
            val uri = data?.data
            if (resultCode == RESULT_OK && uri != null) {
                val app = applicationContext
                Thread {
                            val saved =
                                    runCatching {
                                                requireNotNull(
                                                                app.contentResolver
                                                                        .openOutputStream(uri)
                                                        )
                                                        .use { output ->
                                                            file.inputStream().use {
                                                                it.copyTo(output)
                                                            }
                                                        }
                                            }
                                            .isSuccess
                            file.delete()
                            runOnUiThread {
                                Toast.makeText(
                                                app,
                                                if (saved) "PDF enregistré."
                                                else "Impossible d’enregistrer le PDF.",
                                                Toast.LENGTH_SHORT
                                        )
                                        .show()
                            }
                        }
                        .start()
            } else file.delete()
        }
    }

    override fun onDestroy() {
        connectivity.unregisterNetworkCallback(callback)
        lifecycle.handleLifecycleEvent(Lifecycle.Event.ON_DESTROY)
        super.onDestroy()
    }
}
