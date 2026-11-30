package mg.gestionlocative

import android.app.Activity
import android.content.Intent
import android.net.ConnectivityManager
import android.net.Network
import android.net.Uri
import android.os.Bundle
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.ui.platform.ComposeView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.setViewTreeLifecycleOwner
import androidx.savedstate.SavedStateRegistryController
import androidx.savedstate.SavedStateRegistryOwner
import androidx.savedstate.setViewTreeSavedStateRegistryOwner
import mg.gestionlocative.core.Http
import mg.gestionlocative.sdui.Application

class MainActivity : Activity(), LifecycleOwner, SavedStateRegistryOwner {
    override val lifecycle = LifecycleRegistry(this)
    private val savedState = SavedStateRegistryController.create(this)
    override val savedStateRegistry get() = savedState.savedStateRegistry
    internal var handleBack: (() -> Boolean)? = null
    private val photoListeners = mutableMapOf<String, (PhotoResult) -> Unit>()
    private var picker: String? = null
    private var cameraFile: String? = null
    private var photoResult: PhotoResult? = null

    internal data class PhotoResult(val accepted: Boolean, val file: String?, val uri: Uri?)
    private val wake = mutableIntStateOf(0)
    private val connectivity by lazy { getSystemService(ConnectivityManager::class.java) }
    private val callback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            runOnUiThread { wake.intValue++ }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        savedState.performRestore(savedInstanceState)
        picker = savedInstanceState?.getString("sélecteur")
        cameraFile = savedInstanceState?.getString("photo")
        if (savedInstanceState?.containsKey("accepté") == true) {
            val uri = savedInstanceState.getString("uri")?.let(Uri::parse)
            photoResult = PhotoResult(savedInstanceState.getBoolean("accepté"), cameraFile, uri)
        }
        lifecycle.handleLifecycleEvent(Lifecycle.Event.ON_CREATE)
        val http = Http(applicationContext)
        val view = ComposeView(this).apply {
            id = R.id.contenu
            setViewTreeLifecycleOwner(this@MainActivity)
            setViewTreeSavedStateRegistryOwner(this@MainActivity)
            setContent { MaterialTheme { Application(http, wake.intValue) } }
        }
        setContentView(view)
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
        photoResult?.let {
            outState.putBoolean("accepté", it.accepted)
            outState.putString("uri", it.uri?.toString())
        }
    }

    internal fun listenForPhoto(id: String, listener: (PhotoResult) -> Unit) {
        photoListeners[id] = listener
        deliverPhoto()
    }

    internal fun stopListeningForPhoto(id: String) { photoListeners.remove(id) }

    private fun deliverPhoto() {
        val result = photoResult ?: return
        val listener = photoListeners[picker] ?: return
        picker = null
        cameraFile = null
        photoResult = null
        listener(result)
    }

    @Suppress("DEPRECATION")
    internal fun pickPhoto(id: String, intent: Intent, file: String? = null) {
        startActivityForResult(intent, 31)
        picker = id
        cameraFile = file
        photoResult = null
    }

    @Deprecated("Navigation arrière pour Android 7 et versions suivantes.")
    override fun onBackPressed() {
        if (handleBack?.invoke() != true) super.onBackPressed()
    }

    @Deprecated("Résultat des sélecteurs Android.")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == 31) {
            photoResult = PhotoResult(resultCode == RESULT_OK, cameraFile, data?.data)
            deliverPhoto()
        }
    }

    override fun onDestroy() {
        connectivity.unregisterNetworkCallback(callback)
        lifecycle.handleLifecycleEvent(Lifecycle.Event.ON_DESTROY)
        super.onDestroy()
    }
}
