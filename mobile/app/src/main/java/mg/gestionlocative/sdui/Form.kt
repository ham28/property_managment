package mg.gestionlocative.sdui

import android.app.DatePickerDialog
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.OffsetMapping
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.TransformedText
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import java.util.Calendar
import java.util.Locale
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import kotlinx.serialization.json.*
import mg.gestionlocative.core.Submission
import mg.gestionlocative.core.setAttachment

@Composable
internal fun RenderForm(node: JsonObject, context: RenderContext, captures: ScreenAttachments) {
    val submit = node.obj("submit") ?: return
    val endpoint = submit.string("endpoint") ?: return
    val method = submit.string("method")?.takeIf { it == "POST" || it == "PUT" } ?: return
    val fields = node.formFields()
    val allInputs = fields.inputFields()
    val draft = remember(endpoint) { context.drafts.get(endpoint) }
    val values = draft.values
    val lists = draft.lists
    val checks = draft.checks
    val files = draft.files
    var errors by remember(endpoint) { mutableStateOf(emptyMap<String, String>()) }
    var busy by remember(endpoint) { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    val fieldKeys = allInputs.mapNotNull { it.string("key") }.toSet()
    val captureKeys = captures.fields.mapNotNull { it.string("key") }.toSet() - fieldKeys

    fun value(field: JsonObject) = values[field.string("key")] ?: field.string("value").orEmpty()
    fun entries(field: JsonObject) = lists[field.string("key")] ?: field.labels("value")
    fun waiting(field: JsonObject) = context.queued(endpoint, field.string("key").orEmpty())
    fun checked(field: JsonObject): Set<JsonElement> {
        checks[field.string("key")]?.let {
            return it
        }
        val pending = waiting(field)
        return field.array("value")
                .filterNot { (it as? JsonPrimitive)?.contentOrNull?.let(pending::contains) == true }
                .toSet()
    }

    fun send() {
        if (busy) return
        val inputs = fields.visibleFormFields(values).inputFields()
        val immediateKeys =
                (inputs + captures.fields)
                        .filter { it.uploadEndpoint() != null }
                        .mapNotNull { it.string("key") }
                        .toSet()
        if (immediateKeys.any { it in captures.uploads }) return
        val visibleKeys = inputs.mapNotNull { it.string("key") }.toSet() - immediateKeys
        val attachments =
                captures.files.toMap().filterKeys { it in captureKeys && it !in immediateKeys } +
                        files.filterKeys { it in visibleKeys }
        errors =
                inputs
                        .mapNotNull { field ->
                            val name = requireNotNull(field.string("key"))
                            if (name in immediateKeys) return@mapNotNull null
                            val raw = field.preparedValue(value(field))
                            val patternError = field.patternError(raw)
                            val missing =
                                    when (field.type()) {
                                        in captureTypes ->
                                                name !in attachments &&
                                                        field.string("image_url").isNullOrBlank()
                                        "switch" -> false
                                        "list" -> listValue(entries(field)).isEmpty()
                                        "checklist" ->
                                                checklistValue(field.checkOptions(), checked(field))
                                                        .isEmpty()
                                        else -> raw.isBlank()
                                    }
                            when {
                                field.flag("required") && missing ->
                                        name to "Ce champ est obligatoire."
                                patternError != null -> name to patternError
                                !missing && field.type() == "money" && parseMoney(raw) == null ->
                                        name to "Saisissez un montant entier."
                                !missing &&
                                        field.type() == "number" &&
                                        raw.toBigDecimalOrNull() == null ->
                                        name to "Saisissez un nombre valide."
                                else -> null
                            }
                        }
                        .toMap()
        captures.errors.clear()
        captures.fields.forEach { field ->
            val name = field.string("key")
            if (name != null &&
                            name in captureKeys &&
                            name !in immediateKeys &&
                            field.flag("required") &&
                            name !in attachments
            ) {
                captures.errors[name] = "Ce champ est obligatoire."
            }
        }
        if (errors.isNotEmpty() || captures.errors.isNotEmpty()) return
        val offline = submit.flag("offline_queue")
        val optimistic = submit.patches()
        val payload = buildJsonObject {
            inputs.filter { it.type() !in captureTypes }.forEach { field ->
                put(
                        requireNotNull(field.string("key")),
                        when (field.type()) {
                            "list" -> listValue(entries(field))
                            "checklist" -> checklistValue(field.checkOptions(), checked(field))
                            else -> field.inputValue(field.preparedValue(value(field)))
                        }
                )
            }
            if (offline) put("request_id", requestId())
        }
        focus.clearFocus()
        busy = true
        scope.launch {
            try {
                val result =
                        context.submit(
                                Submission(
                                        endpoint,
                                        method,
                                        payload,
                                        attachments,
                                        optimistic,
                                        context.path
                                ),
                                offline
                        )
                if (result.ok) context.drafts.clear(endpoint)
                errors = result.errors
                captures.errors.putAll(errors.filterKeys { it in captureKeys })
                context.finish(result)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                context.finish(
                        FormResult(
                                false,
                                "Impossible d’envoyer le formulaire.",
                                emptyMap(),
                                null,
                                null
                        )
                )
            } finally {
                busy = false
            }
        }
    }

    val cancel = node.obj("cancel")?.string("label")
    val controls: @Composable () -> Unit = {
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            ActionButton(
                    submit.string("label").orEmpty(),
                    submit.string("tone"),
                    !busy && captures.uploads.values.none { it == UploadState.SENDING },
                    click = ::send
            )
            if (cancel != null)
                    ActionButton(cancel, "secondary", !busy) { context.act(Action.Back()) }
        }
    }

    @Composable
    fun RenderInput(field: JsonObject, compact: Boolean = false) {
        val name = requireNotNull(field.string("key"))
        key(name) {
            if (field.type() in captureTypes) {
                CaptureField(field, context, captures, files[name], errors[name], compact) { file ->
                    files.setAttachment(name, file)
                    errors = errors - name
                }
            } else if (field.type() == "list") {
                ListInput(field, entries(field), errors[name]) { lines ->
                    lists[name] = lines
                    errors = errors - name
                }
            } else if (field.type() == "checklist") {
                ChecklistInput(field, checked(field), waiting(field), errors[name]) { selection ->
                    checks[name] = selection
                    errors = errors - name
                }
            } else {
                Input(field, value(field), errors[name]) { raw ->
                    values[name] = raw
                    errors = errors - name
                }
            }
        }
    }

    val visibleFields = fields.visibleFormFields(values)
    if (visibleFields.isNotEmpty() || errors.isNotEmpty()) {
        Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(FieldGap)) {
            visibleFields.forEach { field ->
                when (field.type()) {
                    "row" ->
                            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                                field.rowFields().forEach { child ->
                                    Box(Modifier.weight(1f)) { RenderInput(child, compact = true) }
                                }
                            }
                    "chips" ->
                            Chips(field) { item ->
                                fillChip(visibleFields.inputFields(), field, item, values)?.let {
                                    errors = errors - it
                                }
                            }
                    else ->
                            if (field.string("key") != null) RenderInput(field)
                            else RenderElement(field, context, captures)
                }
            }
            errors.filterKeys { it !in fieldKeys && it !in captureKeys }.values.forEach {
                FieldMessage(it, null)
            }
        }
    }
    if (context.pinForms || cancel != null) {
        val latest by rememberUpdatedState(controls)
        val slot = node.string("id") + "|" + endpoint
        DisposableEffect(context.footer, slot) {
            context.footer.forms[slot] = { latest() }
            onDispose { context.footer.forms.remove(slot) }
        }
    } else {
        controls()
    }
}

@Composable
private fun ChecklistInput(
        field: JsonObject,
        checked: Set<JsonElement>,
        waiting: Set<String>,
        error: String?,
        change: (Set<JsonElement>) -> Unit
) {
    val options = field.checkOptions()
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(field.string("label").orEmpty(), style = MaterialTheme.typography.labelLarge)
        options.forEach { option ->
            val selected = option.value in checked
            val queued = option.value.contentOrNull?.let(waiting::contains) == true
            Row(
                    Modifier.fillMaxWidth().heightIn(min = 48.dp).toggleable(
                                    value = selected,
                                    enabled = !queued,
                                    role = Role.Checkbox
                            ) {
                        change(if (it) checked + option.value else checked - option.value)
                    },
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalAlignment = Alignment.CenterVertically
            ) {
                Checkbox(checked = selected, onCheckedChange = null, enabled = !queued)
                Text(option.label + if (queued) " · En attente d'envoi" else "")
            }
        }
        field.string("total_label")?.let {
            Text(
                    "$it · ${checklistTotal(options, checked)}",
                    style = MaterialTheme.typography.labelLarge
            )
        }
        FieldMessage(error, field.string("hint"))
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ListInput(
        field: JsonObject,
        lines: List<String>,
        error: String?,
        change: (List<String>) -> Unit
) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(field.string("label").orEmpty(), style = MaterialTheme.typography.labelLarge)
        lines.forEachIndexed { index, value ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                        value,
                        { text -> change(lines.toMutableList().apply { set(index, text) }) },
                        Modifier.weight(1f).heightIn(min = FieldHeight),
                        placeholder = field.string("item_placeholder")?.let { { Text(it) } },
                        shape = FieldShape,
                        singleLine = true,
                        isError = error != null
                )
                TextButton(
                        onClick = { change(lines.filterIndexed { i, _ -> i != index }) },
                        modifier = Modifier.heightIn(min = 48.dp)
                ) { Text("Supprimer") }
            }
        }
        ActionButton(field.string("add_label") ?: "Ajouter", "secondary") { change(lines + "") }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            field.labels("suggestions").forEach { suggestion ->
                AssistChip(
                        onClick = { change(lines + suggestion) },
                        label = { Text(suggestion) },
                        modifier = Modifier.heightIn(min = 48.dp),
                        shape = FieldShape
                )
            }
        }
        FieldMessage(error, field.string("hint"))
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Chips(node: JsonObject, fill: (String) -> Unit) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        node.labels("items").forEach { item ->
            AssistChip(
                    onClick = { fill(item) },
                    label = { Text(item) },
                    modifier = Modifier.heightIn(min = 48.dp),
                    shape = FieldShape
            )
        }
    }
}

@Composable
internal fun FieldMessage(error: String?, hint: String?) {
    (error ?: hint)?.let {
        Text(
                it,
                color = if (error == null) SecondaryText else MaterialTheme.colorScheme.error,
                style = MaterialTheme.typography.bodySmall
        )
    }
}

@Composable
private fun Input(field: JsonObject, value: String, error: String?, change: (String) -> Unit) {
    val kind = field.type()
    val label = field.string("label").orEmpty() + if (field.flag("required")) " *" else ""
    val hint = field.string("hint")
    val placeholder = field.string("placeholder")
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        if (kind == "switch") {
            Row(
                    Modifier.fillMaxWidth().heightIn(min = FieldHeight),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically
            ) {
                Text(label, Modifier.weight(1f), style = MaterialTheme.typography.labelLarge)
                Switch(checked = value == "true", onCheckedChange = { change(it.toString()) })
            }
        } else {
            Text(label, style = MaterialTheme.typography.labelLarge)
            when (kind) {
                "segmented" ->
                        SingleChoiceSegmentedButtonRow(
                                Modifier.fillMaxWidth().heightIn(min = 48.dp)
                        ) {
                            val options =
                                    field.objects("options")
                                            .filter { it.string("value") != null }
                                            .take(3)
                            options.forEachIndexed { index, option ->
                                val id = option.string("value").orEmpty()
                                SegmentedButton(
                                        selected = value == id,
                                        onClick = { change(id) },
                                        shape =
                                                SegmentedButtonDefaults.itemShape(
                                                        index,
                                                        options.size
                                                ),
                                        colors =
                                                SegmentedButtonDefaults.colors(
                                                        activeContainerColor =
                                                                MaterialTheme.colorScheme.surface,
                                                        inactiveContainerColor =
                                                                MaterialTheme.colorScheme
                                                                        .secondaryContainer,
                                                        activeBorderColor =
                                                                if (error == null) FieldBorder
                                                                else
                                                                        MaterialTheme.colorScheme
                                                                                .error,
                                                        inactiveBorderColor =
                                                                if (error == null) FieldBorder
                                                                else MaterialTheme.colorScheme.error
                                                ),
                                        icon = {}
                                ) { Text(option.string("label").orEmpty()) }
                            }
                        }
                "select" -> {
                    var expanded by remember { mutableStateOf(false) }
                    val options = field.objects("options")
                    val selection =
                            options.firstOrNull { it.string("value") == value }?.string("label")
                    Box(Modifier.fillMaxWidth()) {
                        PickerButton(selection, placeholder ?: "Choisir", error) { expanded = true }
                        DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                            options.forEach { option ->
                                val key = option.string("value")
                                if (key != null)
                                        DropdownMenuItem(
                                                text = { Text(option.string("label").orEmpty()) },
                                                onClick = {
                                                    change(key)
                                                    expanded = false
                                                }
                                        )
                            }
                        }
                    }
                }
                "date" -> {
                    val android = LocalContext.current
                    val parts = value.split("-")
                    val display =
                            value.takeIf { it.isNotBlank() }?.let {
                                if (parts.size == 3) parts.reversed().joinToString("/") else value
                            }
                    PickerButton(display, placeholder ?: "Choisir une date", error) {
                        val now = Calendar.getInstance()
                        DatePickerDialog(
                                        android,
                                        { _, year, month, day ->
                                            change(
                                                    String.format(
                                                            Locale.ROOT,
                                                            "%04d-%02d-%02d",
                                                            year,
                                                            month + 1,
                                                            day
                                                    )
                                            )
                                        },
                                        parts.getOrNull(0)?.toIntOrNull() ?: now.get(Calendar.YEAR),
                                        parts.getOrNull(1)?.toIntOrNull()?.minus(1)
                                                ?: now.get(Calendar.MONTH),
                                        parts.getOrNull(2)?.toIntOrNull()
                                                ?: now.get(Calendar.DAY_OF_MONTH)
                                )
                                .show()
                    }
                }
                else -> {
                    var showPassword by remember { mutableStateOf(false) }
                    val toggle: (@Composable () -> Unit)? =
                            if (kind == "password") {
                                {
                                    IconButton(onClick = { showPassword = !showPassword }) {
                                        Icon(
                                                requireNotNull(
                                                        icon(if (showPassword) "eye-off" else "eye")
                                                ),
                                                if (showPassword) "Masquer le mot de passe"
                                                else "Afficher le mot de passe"
                                        )
                                    }
                                }
                            } else null
                    OutlinedTextField(
                            value = if (kind == "money") compactMoney(value) else value,
                            onValueChange = {
                                change(if (kind == "money") compactMoney(it) else it)
                            },
                            modifier = Modifier.fillMaxWidth().heightIn(min = FieldHeight),
                            isError = error != null,
                            shape = FieldShape,
                            trailingIcon = toggle,
                            placeholder = placeholder?.let { { Text(it, color = SecondaryText) } },
                            singleLine = kind != "textarea",
                            minLines = if (kind == "textarea") 3 else 1,
                            colors =
                                    OutlinedTextFieldDefaults.colors(
                                            unfocusedContainerColor =
                                                    MaterialTheme.colorScheme.surface,
                                            focusedContainerColor =
                                                    MaterialTheme.colorScheme.surface,
                                            errorContainerColor = MaterialTheme.colorScheme.surface,
                                            unfocusedBorderColor = FieldBorder
                                    ),
                            visualTransformation =
                                    when {
                                        kind == "password" && !showPassword ->
                                                PasswordVisualTransformation()
                                        kind == "money" -> MoneyTransformation
                                        else -> VisualTransformation.None
                                    },
                            keyboardOptions =
                                    KeyboardOptions(
                                            keyboardType =
                                                    when (kind) {
                                                        "number" -> KeyboardType.Decimal
                                                        "money" -> KeyboardType.Number
                                                        "phone" -> KeyboardType.Phone
                                                        "password" -> KeyboardType.Password
                                                        else -> KeyboardType.Text
                                                    }
                                    )
                    )
                }
            }
        }
        FieldMessage(error, hint)
    }
}

@Composable
private fun PickerButton(value: String?, placeholder: String, error: String?, click: () -> Unit) {
    Surface(
            onClick = click,
            modifier = Modifier.fillMaxWidth().heightIn(min = FieldHeight),
            shape = FieldShape,
            color = MaterialTheme.colorScheme.surface,
            border =
                    BorderStroke(
                            1.dp,
                            if (error != null) MaterialTheme.colorScheme.error else FieldBorder
                    )
    ) {
        Box(
                Modifier.padding(horizontal = 16.dp, vertical = 12.dp),
                contentAlignment = Alignment.CenterStart
        ) {
            Text(
                    value ?: placeholder,
                    color = if (value == null) SecondaryText else LocalContentColor.current
            )
        }
    }
}

private val MoneyTransformation = VisualTransformation { text ->
    val formatted = formatMoney(text.text)
    val positions = formatted.indices.filter { formatted[it] != ' ' }
    TransformedText(
            AnnotatedString(formatted),
            object : OffsetMapping {
                override fun originalToTransformed(offset: Int) =
                        positions.getOrElse(offset) { formatted.length }
                override fun transformedToOriginal(offset: Int) = positions.count { it < offset }
            }
    )
}
