package mg.gestionlocative.sdui

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import mg.gestionlocative.core.Http
import mg.gestionlocative.MainActivity
import mg.gestionlocative.core.Submission
import mg.gestionlocative.native.PdfViewer

private const val LOGIN = "/api/ui/login"
private const val HOME = "/api/ui/home"

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun Application(http: Http, wake: Int) {
    var session by remember { mutableStateOf(http.token) }
    var navigator by rememberSaveable {
        mutableStateOf(arrayListOf(if (session == null) LOGIN else HOME))
    }
    val path = navigator.last()
    var revision by remember { mutableIntStateOf(0) }
    var screen by remember(path, session) { mutableStateOf<Screen?>(null) }
    var failure by remember(path, session) { mutableStateOf<String?>(null) }
    var confirm by remember { mutableStateOf<Action.Confirm?>(null) }
    var pdf by remember { mutableStateOf<String?>(null) }
    val snack = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()

    fun back() {
        if (pdf != null) pdf = null
        else if (navigator.size > 1) navigator = ArrayList(navigator.dropLast(1))
    }

    fun action(action: Action?) {
        when (action) {
            is Action.Navigate -> if (action.target != path) navigator = ArrayList(navigator + action.target)
            Action.Back -> back()
            Action.Refresh -> revision++
            is Action.OpenPdf -> pdf = action.url
            is Action.Confirm -> confirm = action
            null -> Unit
        }
    }

    fun applyResult(result: FormResult) {
        if (result.ok) {
            result.token?.takeIf { it.isNotBlank() }?.let {
                http.token = it
                session = it
            }
            action(result.next)
        }
    }

    LaunchedEffect(path, session, revision) {
        failure = null
        try {
            val reply = withContext(Dispatchers.IO) { http.screen(path, session) }
            when (reply.code) {
                200 -> screen = parseScreen(reply.body)
                401 -> {
                    http.token = null
                    session = null
                    if (path != LOGIN) {
                        navigator = arrayListOf(LOGIN)
                    } else failure = "Connexion requise."
                }
                404 -> failure = "Écran introuvable."
                else -> failure = "L’écran est indisponible."
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            failure = "Impossible de charger l’écran."
        }
    }

    suspend fun submit(submission: Submission, offline: Boolean): FormResult {
        val sendingSession = session
        return withContext(Dispatchers.IO) {
            try {
                val reply = http.submit(submission, sendingSession)
                val result = parseFormResult(reply.body)
                result.copy(ok = reply.code == 200 && result.ok, token = reply.token ?: result.token)
            } catch (unavailable: IOException) {
                if (!offline) throw unavailable
                http.queue(sendingSession).enqueue(submission)
                FormResult(true, "Demande enregistrée hors ligne.", emptyMap(), null, null)
            }
        }
    }

    val latestAction by rememberUpdatedState<(FormResult) -> Unit>({ applyResult(it) })
    LaunchedEffect(wake, session) {
        val replaySession = session
        try {
            val replies = withContext(Dispatchers.IO) {
                buildList { http.queue(replaySession).replay({ http.submit(it, replaySession) }) { add(it) } }
            }
            for (reply in replies) {
                val parsed = parseFormResult(reply.body)
                val result = parsed.copy(ok = reply.code == 200 && parsed.ok, token = reply.token ?: parsed.token)
                latestAction(result)
                val message = (listOf(result.message) + result.errors.values).joinToString("\n")
                scope.launch { snack.showSnackbar(message) }
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            snack.showSnackbar("Impossible de rejouer les demandes hors ligne.")
        }
    }

    val activity = LocalContext.current as MainActivity
    DisposableEffect(activity) {
        activity.handleBack = {
            val handled = pdf != null || navigator.size > 1
            if (handled) back()
            handled
        }
        onDispose { activity.handleBack = null }
    }
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(if (pdf == null) screen?.title.orEmpty() else "Document") },
                navigationIcon = {
                    if (pdf != null || navigator.size > 1) TextButton(onClick = { back() }) { Text("Retour") }
                }
            )
        },
        bottomBar = {
            val tabs = screen?.tabs.orEmpty().filter { it.string("target") != null }
            if (pdf == null && tabs.isNotEmpty()) {
                NavigationBar {
                    tabs.forEach { tab ->
                        val target = requireNotNull(tab.string("target"))
                        val symbol = icon(tab.string("icon"))
                        NavigationBarItem(
                            selected = target == path,
                            onClick = { action(Action.Navigate(target)) },
                            icon = { if (symbol != null) Text(symbol) },
                            label = { Text(tab.string("label").orEmpty()) }
                        )
                    }
                }
            }
        },
        snackbarHost = { SnackbarHost(snack) }
    ) { padding ->
        val document = pdf
        if (document != null) {
            Column(Modifier.padding(padding).padding(16.dp).verticalScroll(rememberScrollState())) {
                PdfViewer(http, document, session)
            }
        } else key(path, session) {
            Column(
                Modifier.padding(padding).fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                val current = screen
                if (failure != null) {
                    Text(failure.orEmpty())
                    Button(onClick = { revision++ }) { Text("Réessayer") }
                } else if (current == null) {
                    CircularProgressIndicator()
                }
                if (current != null) {
                    val environment = RenderContext(http, session, ::action, ::submit, ::applyResult)
                    RenderElements(current.elements, environment)
                }
            }
        }
    }
    confirm?.let { pending ->
        AlertDialog(
            onDismissRequest = { confirm = null },
            text = { Text(pending.message) },
            confirmButton = { TextButton(onClick = { confirm = null; action(pending.then) }) { Text("Confirmer") } },
            dismissButton = { TextButton(onClick = { confirm = null }) { Text("Annuler") } }
        )
    }
}
