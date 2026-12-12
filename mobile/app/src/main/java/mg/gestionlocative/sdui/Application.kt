package mg.gestionlocative.sdui

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import java.io.IOException
import java.text.SimpleDateFormat
import java.util.Locale
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.put
import mg.gestionlocative.MainActivity
import mg.gestionlocative.core.Http
import mg.gestionlocative.core.QueueItem
import mg.gestionlocative.core.Reply
import mg.gestionlocative.core.SCREEN_LIMIT
import mg.gestionlocative.core.Submission
import mg.gestionlocative.core.nextPercent
import mg.gestionlocative.core.reach
import mg.gestionlocative.native.PdfViewer

private val authScreens = setOf(LOGIN, "/api/ui/register", "/api/ui/register/locataire")

private const val FULL_INTERVAL = 60 * 60 * 1000L
private const val ROOTS_INTERVAL = 15 * 60 * 1000L

@Composable
internal fun Application(http: Http, wake: Int, signal: Int, online: Boolean) {
    val activity = LocalContext.current as MainActivity
    var session by remember { mutableStateOf(http.token) }
    var navigator by rememberSaveable {
        mutableStateOf(arrayListOf(if (session == null) LOGIN else HOME))
    }
    val path = navigator.last()
    var revision by remember { mutableIntStateOf(0) }
    var screen by remember(path, session) { mutableStateOf<Screen?>(null) }
    var failure by remember(path, session) { mutableStateOf<String?>(null) }
    var confirm by remember { mutableStateOf<Action.Confirm?>(null) }
    var command by remember(path, session) { mutableStateOf<Action.Submit?>(null) }
    var pdf by remember { mutableStateOf<String?>(null) }
    var loggingOut by remember { mutableStateOf(false) }
    val footer = remember(path, session) { ScreenFooter() }
    val snack = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()
    val drafts = remember(session) { FormDrafts() }
    var pending by remember(session) { mutableIntStateOf(0) }
    var refused by remember(session) { mutableIntStateOf(0) }
    var syncing by remember(session) { mutableStateOf(false) }
    var replaying by remember(session) { mutableStateOf(false) }
    var enqueueTick by remember(session) { mutableIntStateOf(0) }
    var queuedValues by
            remember(session) { mutableStateOf(emptyMap<String, Map<String, Set<String>>>()) }
    var pendingItems by remember(session) { mutableStateOf(emptyList<QueueItem>()) }
    var deleting by remember { mutableStateOf<QueueItem?>(null) }
    var logoutWarning by remember { mutableStateOf(false) }
    var exploring by remember(session) { mutableStateOf(false) }
    var preparation by remember(session) { mutableIntStateOf(0) }
    var offlineReady by
            remember(session) { mutableStateOf(session != null && http.offlineReady(session)) }
    var readyNotice by remember(session) { mutableStateOf(false) }
    var cacheStamp by remember(path, session) { mutableStateOf<Long?>(null) }
    var tabsCache by remember(session) { mutableStateOf(emptyList<JsonObject>()) }

    fun refreshPending() {
        val current = session
        val queue = current?.let { runCatching { http.queue(it) }.getOrNull() }
        val total = queue?.let { runCatching { it.pendingCount() }.getOrDefault(0) } ?: 0
        val rejected = queue?.let { runCatching { it.refusedCount() }.getOrDefault(0) } ?: 0
        pending = (total - rejected).coerceAtLeast(0)
        refused = rejected
        queuedValues =
                queue?.let { runCatching { it.queued() }.getOrDefault(emptyMap()) } ?: emptyMap()
        pendingItems =
                queue?.let { runCatching { it.items() }.getOrDefault(emptyList()) } ?: emptyList()
    }

    fun removePending(item: QueueItem) {
        val current = session ?: return
        deleting = null
        scope.launch {
            withContext(Dispatchers.IO) { http.queue(current).delete(item.id) }
            refreshPending()
        }
    }

    fun correct(item: QueueItem) {
        val current = session ?: return
        val target = item.screen ?: return
        val queue = runCatching { http.queue(current) }.getOrNull() ?: return
        val values = runCatching { queue.values(item.id) }.getOrNull() ?: JsonObject(emptyMap())
        val draft = drafts.get(item.endpoint)
        draft.reset()
        for ((key, element) in values) {
            when (element) {
                is JsonPrimitive -> element.contentOrNull?.let { draft.values[key] = it }
                is JsonArray -> {
                    draft.lists[key] = element.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
                    draft.checks[key] = element.toSet()
                }
                else -> Unit
            }
        }
        navigator = ArrayList(navigator + target)
    }

    fun back(count: Int = 1): Boolean {
        when {
            pdf != null -> pdf = null
            navigator.size > 1 -> {
                navigator = ArrayList(navigator.pop(count))
                revision++
            }
            else -> return false
        }
        return true
    }

    fun logout(revoke: Boolean) {
        if (loggingOut) return
        val previous = session
        loggingOut = true
        confirm = null
        pdf = null
        snack.currentSnackbarData?.dismiss()
        navigator = arrayListOf(LOGIN)
        session = null
        scope.launch {
            try {
                withContext(Dispatchers.IO) { http.logout(previous.takeIf { revoke }) }
            } finally {
                loggingOut = false
            }
        }
    }

    fun action(action: Action?) {
        when (action) {
            is Action.Navigate -> {
                navigator = ArrayList(navigator.navigate(action))
                if (action.reset) revision++
            }
            is Action.Back -> if (!back(action.count)) revision++
            Action.Refresh -> revision++
            is Action.OpenPdf -> pdf = action.url
            is Action.Confirm -> confirm = action
            is Action.Submit -> if (command == null) command = action
            Action.Logout ->
                    if (pending > 0 || refused > 0) logoutWarning = true else logout(revoke = true)
            is Action.Share -> {
                val intent =
                        Intent(Intent.ACTION_SEND)
                                .setType("text/plain")
                                .putExtra(Intent.EXTRA_TEXT, action.text)
                activity.startActivity(Intent.createChooser(intent, "Partager"))
            }
            is Action.Call, is Action.Sms -> {
                val intent =
                        when (action) {
                            is Action.Call ->
                                    Intent(Intent.ACTION_DIAL, Uri.parse(contactUri(action.phone)))
                            is Action.Sms ->
                                    Intent(
                                                    Intent.ACTION_SENDTO,
                                                    Uri.parse(contactUri(action.phone, action.text))
                                            )
                                            .putExtra("sms_body", action.text)
                            else -> error("Action de contact inconnue.")
                        }
                try {
                    activity.startActivity(intent)
                } catch (_: android.content.ActivityNotFoundException) {
                    scope.launch {
                        snack.showSnackbar("Aucune application ne peut ouvrir cette action.")
                    }
                }
            }
            null -> Unit
        }
    }

    fun applyResult(result: FormResult) {
        if (loggingOut) return
        refreshPending()
        scope.launch {
            snack.currentSnackbarData?.dismiss()
            snack.showSnackbar(result.message, duration = SnackbarDuration.Short)
        }
        if (!result.ok) return
        val token = result.token?.takeIf { it.isNotBlank() }
        val next = result.next
        if (token != null) {
            http.token = token
            session = token
            navigator = arrayListOf((next as? Action.Navigate)?.target ?: HOME)
        }
        if (token == null || next !is Action.Navigate) action(next)
    }

    LaunchedEffect(path, session, revision, loggingOut) {
        if (loggingOut) return@LaunchedEffect
        if (path == PENDING) {
            failure = null
            refreshPending()
            return@LaunchedEffect
        }
        failure = null
        refreshPending()
        val loadingSession = session
        try {
            val reply = withContext(Dispatchers.IO) { http.screen(path, loadingSession) }
            when (reply.code) {
                200 -> {
                    val patches =
                            if (loadingSession == null) emptyList()
                            else
                                    withContext(Dispatchers.IO) {
                                        runCatching { http.queue(loadingSession).patches(path) }
                                                .getOrDefault(emptyList())
                                    }
                    val loaded = parseScreen(applyPatches(reply.body, patches))
                    screen = loaded
                    val loadedTabs = loaded.tabs.filter { it.string("target") != null }
                    if (loadedTabs.isNotEmpty()) tabsCache = loadedTabs
                    cacheStamp = reply.loadedAt.takeIf { reply.cached }
                }
                401 -> if (path != LOGIN) logout(revoke = false) else failure = "Connexion requise."
                404 -> failure = "Écran introuvable."
                else -> failure = "L’écran est indisponible."
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: IOException) {
            failure =
                    if (path in authScreens) "Première connexion : accès à Internet requis."
                    else "Non disponible hors connexion."
        } catch (_: Exception) {
            failure = "Impossible de charger l’écran."
        }
    }

    suspend fun explore(full: Boolean) {
        if (exploring) return
        val loadingSession = session ?: return
        exploring = true
        if (full) preparation = 0
        try {
            val home =
                    try {
                        withContext(Dispatchers.IO) { http.screen(HOME, loadingSession) }
                    } catch (_: IOException) {
                        return
                    }
            if (home.code != 200) return
            val roots =
                    listOf(HOME) + parseScreen(home.body).tabs.mapNotNull { it.string("target") }
            http.protect(loadingSession, roots.toSet())
            val seeds =
                    if (full) (roots + http.pendingExplore(loadingSession)).distinct() else roots
            val result =
                    withContext(Dispatchers.IO) {
                        reach(
                                seeds,
                                SCREEN_LIMIT,
                                { body ->
                                    runCatching { Json.parseToJsonElement(body).screenLinks() }
                                            .getOrDefault(emptyList<String>() to emptyList())
                                },
                                { done, left ->
                                    preparation = nextPercent(preparation, done, done + left)
                                },
                                { target ->
                                    try {
                                        val reply = http.screen(target, loadingSession)
                                        if (reply.code == 200) reply.body else "{}"
                                    } catch (_: IOException) {
                                        null
                                    }
                                }
                        )
                    }
            http.rememberExplore(loadingSession, result.pending)
            if (result.complete && !offlineReady) {
                http.markOfflineReady(loadingSession)
                offlineReady = true
                readyNotice = true
                delay(4000)
                readyNotice = false
            }
        } finally {
            exploring = false
        }
    }

    var exploredSession by remember { mutableStateOf<String?>(null) }
    var lastFull by remember { mutableLongStateOf(0L) }
    var lastRoots by remember { mutableLongStateOf(0L) }
    var seenSignal by remember { mutableIntStateOf(signal) }

    LaunchedEffect(session, wake, signal, loggingOut) {
        if (loggingOut) return@LaunchedEffect
        val current = session
        val now = System.currentTimeMillis()
        val returning = signal != seenSignal
        seenSignal = signal
        if (current == null) {
            exploredSession = null
            return@LaunchedEffect
        }
        val full =
                current != exploredSession ||
                        http.pendingExplore(current).isNotEmpty() ||
                        (returning && now - lastFull >= FULL_INTERVAL)
        if (!full && now - lastRoots < ROOTS_INTERVAL) return@LaunchedEffect
        exploredSession = current
        if (full) lastFull = now else lastRoots = now
        try {
            explore(full)
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {}
    }

    suspend fun submit(submission: Submission, offline: Boolean): FormResult {
        val sendingSession = session
        return withContext(Dispatchers.IO) {
            try {
                val reply = http.submit(submission, sendingSession)
                val result = parseFormResult(reply.body)
                val ok = reply.code == 200 && result.ok
                if (ok)
                        runCatching {
                            http.queue(sendingSession).discardRefused(submission.endpoint)
                        }
                result.copy(ok = ok, token = reply.token ?: result.token)
            } catch (unavailable: IOException) {
                if (!offline) throw unavailable
                http.queue(sendingSession).enqueue(submission)
                runCatching { http.queue(sendingSession).discardRefused(submission.endpoint) }
                enqueueTick++
                revision++
                FormResult(true, "Demande enregistrée hors ligne.", emptyMap(), null, null)
            }
        }
    }

    LaunchedEffect(command, path, session) {
        val request = command ?: return@LaunchedEffect
        try {
            val payload =
                    if (request.offline) buildJsonObject { put("request_id", requestId()) }
                    else JsonObject(emptyMap())
            applyResult(
                    submit(
                            Submission(
                                    request.endpoint,
                                    "POST",
                                    payload,
                                    emptyMap(),
                                    request.optimistic,
                                    path
                            ),
                            offline = request.offline
                    )
            )
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            applyResult(
                    FormResult(false, "Impossible d’envoyer la demande.", emptyMap(), null, null)
            )
        } finally {
            command = null
        }
    }

    val latestAction by rememberUpdatedState<(FormResult) -> Unit>({ applyResult(it) })

    fun handleReplies(replies: List<Reply>) {
        for (reply in replies) {
            val parsed = parseFormResult(reply.body)
            val result =
                    parsed.copy(
                            ok = reply.code == 200 && parsed.ok,
                            token = reply.token ?: parsed.token
                    )
            val message = (listOf(result.message) + result.errors.values).joinToString("\n")
            latestAction(result.copy(message = message))
        }
    }

    suspend fun synchronize() {
        if (syncing) return
        val current = session ?: return
        syncing = true
        try {
            if (!online) {
                snack.showSnackbar(
                        "Toujours hors connexion, les modifications partiront au retour du réseau."
                )
                return
            }
            val replies =
                    withContext(Dispatchers.IO) {
                        buildList {
                            http.queue(current).replay({ http.submit(it, current) }) { add(it) }
                        }
                    }
            handleReplies(replies)
            refreshPending()
            explore(full = true)
            refreshPending()
            revision++
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            snack.showSnackbar("Impossible de synchroniser.")
        } finally {
            syncing = false
        }
    }

    LaunchedEffect(wake, signal, online, enqueueTick, session, loggingOut) {
        if (loggingOut || !online || replaying) return@LaunchedEffect
        val replaySession = session
        replaying = true
        var attempt = 0
        try {
            while (true) {
                var retry = false
                val replies =
                        withContext(Dispatchers.IO) {
                            buildList {
                                retry =
                                        http.queue(replaySession).replay({
                                                    http.submit(it, replaySession)
                                                }) { add(it) }
                            }
                        }
                handleReplies(replies)
                refreshPending()
                if (replies.isNotEmpty()) revision++
                if (!retry) break
                delay((5L shl attempt.coerceAtMost(5)).coerceAtMost(30L) * 1000)
                attempt++
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            if (!loggingOut) snack.showSnackbar("Impossible de rejouer les demandes hors ligne.")
        } finally {
            replaying = false
            refreshPending()
        }
    }

    val handleBack by rememberUpdatedState { back() }
    DisposableEffect(activity) {
        activity.handleBack = { handleBack() }
        onDispose { activity.handleBack = null }
    }

    val current = screen.takeUnless { loggingOut || path == PENDING }
    val document = pdf
    val elements = current?.elements.orEmpty()
    val keyboardOpen = WindowInsets.ime.getBottom(LocalDensity.current) > 0
    val tabs =
            (current?.takeUnless { it.focused || keyboardOpen }?.tabs
                            ?: if (failure != null && !loggingOut) tabsCache else emptyList())
                    .filter { it.string("target") != null }
    val pinned = remember(elements) { elements.pinnedRows() }
    val pinForms = remember(elements) { elements.formCount() == 1 }
    Scaffold(
            containerColor = MaterialTheme.colorScheme.background,
            bottomBar = {
                if (document == null &&
                                (tabs.isNotEmpty() ||
                                        pinned.isNotEmpty() ||
                                        footer.forms.isNotEmpty())
                ) {
                    Surface(color = MaterialTheme.colorScheme.surface) {
                        Column(Modifier.navigationBarsPadding().imePadding()) {
                            HorizontalDivider(color = Border)
                            if (pinned.isNotEmpty() || footer.forms.isNotEmpty()) {
                                Column(
                                        Modifier.fillMaxWidth()
                                                .padding(
                                                        horizontal = ScreenMargin,
                                                        vertical = 8.dp
                                                ),
                                        verticalArrangement = Arrangement.spacedBy(4.dp)
                                ) {
                                    pinned.forEach { buttons ->
                                        Row(
                                                Modifier.fillMaxWidth(),
                                                horizontalArrangement = Arrangement.spacedBy(8.dp)
                                        ) {
                                            buttons.forEach {
                                                RenderButton(it, ::action, Modifier.weight(1f))
                                            }
                                        }
                                    }
                                    footer.forms.values.forEach { it() }
                                }
                            }
                            if (tabs.isNotEmpty()) {
                                val selected = activeTab(path, tabs, current?.active)
                                NavigationBar(
                                        containerColor = MaterialTheme.colorScheme.surface,
                                        tonalElevation = 0.dp,
                                        windowInsets = WindowInsets(0, 0, 0, 0)
                                ) {
                                    tabs.forEach { tab ->
                                        val target = requireNotNull(tab.string("target"))
                                        NavigationBarItem(
                                                selected = selected == target,
                                                onClick = {
                                                    if (path != target || navigator.size > 1)
                                                            navigator = arrayListOf(target)
                                                },
                                                icon = {
                                                    BadgedBox(
                                                            badge = {
                                                                tab.obj("badge")?.let { badge ->
                                                                    val (background, foreground) =
                                                                            badgeColors(
                                                                                    badge.string(
                                                                                            "tone"
                                                                                    )
                                                                            )
                                                                    val label =
                                                                            badge.string("label")
                                                                                    .orEmpty()
                                                                    if (label.isBlank())
                                                                            Badge(
                                                                                    containerColor =
                                                                                            foreground
                                                                            )
                                                                    else
                                                                            Badge(
                                                                                    containerColor =
                                                                                            foreground,
                                                                                    contentColor =
                                                                                            background
                                                                            ) { Text(label) }
                                                                }
                                                            }
                                                    ) {
                                                        Box(
                                                                Modifier.size(24.dp),
                                                                contentAlignment = Alignment.Center
                                                        ) {
                                                            icon(tab.string("icon"))?.let {
                                                                Icon(it, null)
                                                            }
                                                        }
                                                    }
                                                },
                                                label = { Text(tab.string("label").orEmpty()) }
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            },
            snackbarHost = { SnackbarHost(snack) }
    ) { padding ->
        BoxWithConstraints(Modifier.padding(padding).consumeWindowInsets(padding).fillMaxSize()) {
            val viewportHeight = maxHeight
            key(path, session, document) {
                val centered = current?.centered == true && document == null
                val minContentHeight = if (centered) maxHeight else 0.dp
                val content: @Composable () -> Unit = {
                    Column(
                            Modifier.fillMaxWidth()
                                    .verticalScroll(rememberScrollState())
                                    .heightIn(min = minContentHeight)
                                    .padding(ScreenMargin),
                            verticalArrangement =
                                    Arrangement.spacedBy(
                                            16.dp,
                                            if (centered) Alignment.CenterVertically
                                            else Alignment.Top
                                    )
                    ) {
                        val notice =
                                when {
                                    exploring && !offlineReady ->
                                            "Préparation du mode hors ligne $preparation %"
                                    readyNotice -> "Prêt hors ligne"
                                    else -> null
                                }
                        notice?.let { NoticeBanner(it) }
                        if ((pending > 0 || refused > 0) && !loggingOut && path != PENDING)
                                OfflineBanner(pending, refused, online) {
                                    navigator = ArrayList(navigator + PENDING)
                                }
                        if (path == PENDING && document == null) {
                            ScreenHeading("Modifications en attente", null, false)
                            if (pendingItems.isEmpty()) {
                                Text(
                                        "Aucune modification en attente.",
                                        style = MaterialTheme.typography.bodyMedium,
                                        color = SecondaryText
                                )
                            } else {
                                pendingItems.forEach { item ->
                                    PendingRow(
                                            item,
                                            onCorrect = { correct(item) },
                                            onDelete = { deleting = item }
                                    )
                                }
                            }
                            ActionButton("Synchroniser maintenant", enabled = !syncing) {
                                scope.launch { synchronize() }
                            }
                            ActionButton("Retour", "secondary") { back() }
                        } else if (document != null) {
                            ScreenHeading("Document", null, false)
                            PdfViewer(http, document, session, height = viewportHeight)
                        } else {
                            if (current != null)
                                    ScreenHeading(current.title, current.subtitle, centered)
                            val stamp = cacheStamp
                            if (stamp != null)
                                    Text(
                                            "Données du ${cacheMoment(stamp)}",
                                            style = MaterialTheme.typography.bodySmall,
                                            color = SecondaryText
                                    )
                            if (failure != null && !loggingOut) {
                                Text(failure.orEmpty(), color = MaterialTheme.colorScheme.error)
                                ActionButton("Réessayer") { revision++ }
                                if (navigator.size > 1)
                                        ActionButton("Retour", "secondary") { back() }
                            } else if (current == null) {
                                CircularProgressIndicator(
                                        Modifier.align(Alignment.CenterHorizontally)
                                )
                            }
                            if (current != null) {
                                RenderElements(
                                        elements,
                                        RenderContext(
                                                http,
                                                session,
                                                ::action,
                                                { target ->
                                                    if (target != path)
                                                            navigator =
                                                                    ArrayList(
                                                                            navigator.dropLast(1) +
                                                                                    target
                                                                    )
                                                },
                                                ::submit,
                                                ::applyResult,
                                                footer,
                                                drafts,
                                                { endpoint, key ->
                                                    queuedValues[endpoint]?.get(key).orEmpty()
                                                },
                                                pinForms,
                                                viewportHeight,
                                                path
                                        )
                                )
                            }
                        }
                    }
                }
                if (document == null)
                        PullToRefreshBox(
                                isRefreshing = syncing,
                                onRefresh = { scope.launch { synchronize() } },
                                modifier = Modifier.fillMaxSize()
                        ) { content() }
                else content()
            }
        }
    }
    confirm?.let { dialog ->
        fun resolve(accepted: Boolean) {
            confirm = null
            action(dialog.resolve(accepted))
        }
        AlertDialog(
                onDismissRequest = { resolve(false) },
                text = { Text(dialog.message) },
                confirmButton = { TextButton(onClick = { resolve(true) }) { Text("Confirmer") } },
                dismissButton = { TextButton(onClick = { resolve(false) }) { Text("Annuler") } }
        )
    }
    deleting?.let { item ->
        AlertDialog(
                onDismissRequest = { deleting = null },
                text = { Text("Supprimer « ${item.label} » ?") },
                confirmButton = {
                    TextButton(onClick = { removePending(item) }) { Text("Supprimer") }
                },
                dismissButton = { TextButton(onClick = { deleting = null }) { Text("Annuler") } }
        )
    }
    if (logoutWarning) {
        AlertDialog(
                onDismissRequest = { logoutWarning = false },
                text = {
                    Text(
                            "Des modifications non envoyées seront perdues. Se déconnecter quand même ?"
                    )
                },
                confirmButton = {
                    TextButton(
                            onClick = {
                                logoutWarning = false
                                logout(revoke = true)
                            }
                    ) { Text("Se déconnecter") }
                },
                dismissButton = {
                    TextButton(onClick = { logoutWarning = false }) { Text("Annuler") }
                }
        )
    }
}

@Composable
private fun PendingRow(item: QueueItem, onCorrect: () -> Unit, onDelete: () -> Unit) {
    Surface(
            color = MaterialTheme.colorScheme.surface,
            shape = CardShape,
            modifier = Modifier.fillMaxWidth()
    ) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(item.label, style = MaterialTheme.typography.bodyLarge)
            Text(
                    queueDate(item.created),
                    style = MaterialTheme.typography.bodySmall,
                    color = SecondaryText
            )
            if (item.state == "error") {
                Text(
                        item.message ?: "Refusé par le serveur.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.error
                )
            } else {
                Text(
                        "En attente d’envoi",
                        style = MaterialTheme.typography.bodySmall,
                        color = SecondaryText
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (item.state == "error" && item.screen != null)
                        TextButton(onClick = onCorrect) { Text("Corriger") }
                TextButton(onClick = onDelete) { Text("Supprimer") }
            }
        }
    }
}

private fun queueDate(millis: Long) =
        SimpleDateFormat("dd/MM/yyyy HH:mm", Locale.FRANCE).format(java.util.Date(millis))

private fun cacheMoment(millis: Long) =
        SimpleDateFormat("dd/MM 'à' HH:mm", Locale.FRANCE).format(java.util.Date(millis))

@Composable
private fun NoticeBanner(text: String) {
    Surface(
            color = MaterialTheme.colorScheme.secondaryContainer,
            shape = CardShape,
            modifier = Modifier.fillMaxWidth()
    ) { Text(text, Modifier.padding(12.dp), style = MaterialTheme.typography.bodySmall) }
}

@Composable
private fun OfflineBanner(pending: Int, refused: Int, online: Boolean, onClick: () -> Unit) {
    Surface(
            color = MaterialTheme.colorScheme.secondaryContainer,
            shape = CardShape,
            modifier = Modifier.fillMaxWidth().clickable(onClick = onClick)
    ) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            if (pending > 0)
                    Text(
                            "${if (online) "" else "Hors connexion — "}$pending modification${if (pending > 1) "s" else ""} en attente",
                            style = MaterialTheme.typography.bodySmall
                    )
            if (refused > 0)
                    Text(
                            "$refused modification${if (refused > 1) "s" else ""} refusée${if (refused > 1) "s" else ""}",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.error
                    )
            Text(
                    "Voir le détail",
                    style = MaterialTheme.typography.bodySmall,
                    color = SecondaryText
            )
        }
    }
}

@Composable
private fun ScreenHeading(title: String, subtitle: String?, centered: Boolean) {
    val align = if (centered) TextAlign.Center else TextAlign.Start
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(
                title,
                Modifier.fillMaxWidth(),
                textAlign = align,
                style = MaterialTheme.typography.headlineSmall
        )
        subtitle?.let {
            Text(
                    it,
                    Modifier.fillMaxWidth(),
                    textAlign = align,
                    style = MaterialTheme.typography.bodyMedium,
                    color = SecondaryText
            )
        }
    }
}
