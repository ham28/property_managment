package mg.gestionlocative.sdui

import android.app.DatePickerDialog
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import java.util.Calendar
import java.util.Locale
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import kotlinx.serialization.json.*
import mg.gestionlocative.core.Attachment
import mg.gestionlocative.core.Submission

private val fieldTypes = setOf("text", "number", "date", "select", "textarea", "phone", "password")
private val captureTypes = setOf("photo_picker", "signature_pad")

@Composable
internal fun RenderForm(node: JsonObject, context: RenderContext, captures: ScreenAttachments) {
    val submit = node.obj("submit") ?: return
    val endpoint = submit.string("endpoint") ?: return
    val method = submit.string("method")?.takeIf { it == "POST" || it == "PUT" } ?: return
    val fields = node.objects("fields").filter {
        !it.string("key").isNullOrBlank() && (it.type() in fieldTypes || it.type() in captureTypes)
    }
    val values = remember { mutableStateMapOf<String, String>() }
    val files = remember { mutableStateMapOf<String, Attachment>() }
    var errors by remember { mutableStateOf(emptyMap<String, String>()) }
    var message by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        fields.forEach { field ->
            val name = requireNotNull(field.string("key"))
            key(name) {
                if (field.type() in captureTypes) {
                    CaptureField(field, files[name], errors[name]) { file ->
                        if (file == null) files.remove(name) else files[name] = file
                        errors = errors - name
                    }
                } else {
                    Input(
                        field, values[name] ?: field.string("value").orEmpty(), errors[name],
                    ) { value ->
                        values[name] = value
                        errors = errors - name
                    }
                }
            }
        }
        val fieldKeys = fields.mapNotNull { it.string("key") }.toSet()
        val captureKeys = captures.fields.mapNotNull { it.string("key") }.toSet() - fieldKeys
        errors.filterKeys { it !in fieldKeys && it !in captureKeys }.values.forEach {
            Text(it, color = MaterialTheme.colorScheme.error)
        }
        if (message.isNotEmpty()) Text(message)
        Button(enabled = !busy, onClick = {
            val attachments = captures.files.toMap().filterKeys { it in captureKeys } + files
            val inputs = buildJsonObject {
                fields.filter { it.type() in fieldTypes }.forEach { field ->
                    val name = requireNotNull(field.string("key"))
                    val value = values[name] ?: field.string("value").orEmpty()
                    val number = if (field.type() == "number") value.toBigDecimalOrNull() else null
                    val selected = if (field.type() == "select") field.objects("options")
                        .firstOrNull { it.string("value") == value }?.get("value") else null
                    put(name, selected ?: number?.let(::JsonPrimitive) ?: JsonPrimitive(value))
                }
            }
            errors = fields.mapNotNull { field ->
                val name = requireNotNull(field.string("key"))
                val missing = if (field.type() in captureTypes) name !in attachments else inputs.string(name).isNullOrBlank()
                when {
                    field.flag("required") && missing -> name to "Ce champ est obligatoire."
                    field.type() == "number" && !missing && inputs.string(name)?.toBigDecimalOrNull() == null ->
                        name to "Saisissez un nombre valide."
                    else -> null
                }
            }.toMap()
            captures.errors.clear()
            captures.fields.forEach { field ->
                val name = field.string("key")
                if (name != null && name in captureKeys && field.flag("required") && name !in attachments) {
                    captures.errors[name] = "Ce champ est obligatoire."
                }
            }
            message = ""
            if (errors.isEmpty() && captures.errors.isEmpty()) {
                busy = true
                scope.launch {
                    try {
                        val result = context.submit(Submission(endpoint, method, inputs, attachments), submit.flag("offline_queue"))
                        message = result.message
                        errors = result.errors
                        captures.errors.putAll(errors.filterKeys { it in captureKeys })
                        context.finish(result)
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (_: Exception) {
                        message = "Impossible d’envoyer le formulaire."
                    } finally {
                        busy = false
                    }
                }
            }
        }) { Text(submit.string("label").orEmpty()) }
    }
}

@Composable
private fun Input(field: JsonObject, value: String, error: String?, change: (String) -> Unit) {
    val label = field.string("label").orEmpty() + if (field.flag("required")) " *" else ""
    val hint = field.string("hint")
    val support: (@Composable () -> Unit)? = (error ?: hint)?.let { message -> { Text(message) } }
    when (field.type()) {
        "select" -> {
            var expanded by remember { mutableStateOf(false) }
            val options = field.objects("options")
            val selection = options.firstOrNull { it.string("value") == value }?.string("label")
            Text(label)
            Box {
                OutlinedButton(onClick = { expanded = true }) { Text(selection ?: "Choisir") }
                DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                    options.forEach { option ->
                        DropdownMenuItem(text = { Text(option.string("label").orEmpty()) }, onClick = {
                            option.string("value")?.let(change)
                            expanded = false
                        })
                    }
                }
            }
            (error ?: hint)?.let { Text(it, color = if (error == null) LocalContentColor.current else MaterialTheme.colorScheme.error) }
        }
        "date" -> {
            val android = LocalContext.current
            Text(label)
            OutlinedButton(onClick = {
                val now = Calendar.getInstance()
                val parts = value.split("-").mapNotNull { it.toIntOrNull() }
                DatePickerDialog(android, { _, year, month, day ->
                    change(String.format(Locale.ROOT, "%04d-%02d-%02d", year, month + 1, day))
                }, parts.getOrNull(0) ?: now.get(Calendar.YEAR),
                    parts.getOrNull(1)?.minus(1) ?: now.get(Calendar.MONTH),
                    parts.getOrNull(2) ?: now.get(Calendar.DAY_OF_MONTH)).show()
            }) { Text(value.ifBlank { "Choisir une date" }) }
            (error ?: hint)?.let { Text(it, color = if (error == null) LocalContentColor.current else MaterialTheme.colorScheme.error) }
        }
        else -> OutlinedTextField(
            value = value, onValueChange = change, modifier = Modifier.fillMaxWidth(),
            label = { Text(label) }, isError = error != null, supportingText = support,
            singleLine = field.type() != "textarea",
            visualTransformation = if (field.type() == "password") PasswordVisualTransformation() else VisualTransformation.None,
            keyboardOptions = KeyboardOptions(keyboardType = when (field.type()) {
                "number" -> KeyboardType.Decimal
                "phone" -> KeyboardType.Phone
                "password" -> KeyboardType.Password
                else -> KeyboardType.Text
            })
        )
    }
}
