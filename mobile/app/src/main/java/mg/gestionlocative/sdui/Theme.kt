package mg.gestionlocative.sdui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

internal val Border = Color(0xFFE3E8E5)
internal val FieldBorder = Color(0xFF9FB3AB)
internal val SecondaryText = Color(0xFF4F605A)
internal val FieldShape = RoundedCornerShape(12.dp)
internal val CardShape = RoundedCornerShape(16.dp)
internal val ScreenMargin = 20.dp
internal val FieldGap = 18.dp
internal val FieldHeight = 58.dp
internal val ButtonHeight = 56.dp

private val palette = lightColorScheme(
    primary = Color(0xFF0F6E5B), onPrimary = Color.White,
    primaryContainer = Color(0xFFE8ECEA), onPrimaryContainer = Color(0xFF0F6E5B),
    secondary = SecondaryText, onSecondary = Color.White,
    secondaryContainer = Color(0xFFE8ECEA), onSecondaryContainer = Color(0xFF0F6E5B),
    background = Color(0xFFF6F7F5), surface = Color.White,
    onBackground = Color(0xFF1B2B27), onSurface = Color(0xFF1B2B27),
    onSurfaceVariant = SecondaryText, surfaceVariant = Color(0xFFF6F7F5),
    surfaceContainer = Color.White, surfaceContainerHigh = Color.White,
    outline = FieldBorder, outlineVariant = Border,
    error = Color(0xFFB91C1C), onError = Color.White,
    errorContainer = Color(0xFFFEE2E2), onErrorContainer = Color(0xFF7F1D1D)
)

private val type = Typography(
    headlineSmall = TextStyle(fontSize = 28.sp, lineHeight = 34.sp, fontWeight = FontWeight.Bold),
    titleMedium = TextStyle(fontSize = 17.sp, lineHeight = 23.sp, fontWeight = FontWeight.SemiBold),
    bodyLarge = TextStyle(fontSize = 17.sp, lineHeight = 24.sp),
    bodyMedium = TextStyle(fontSize = 15.sp, lineHeight = 21.sp),
    bodySmall = TextStyle(fontSize = 13.sp, lineHeight = 18.sp),
    labelLarge = TextStyle(fontSize = 16.sp, lineHeight = 21.sp, fontWeight = FontWeight.SemiBold),
    labelMedium = TextStyle(fontSize = 13.sp, lineHeight = 18.sp, fontWeight = FontWeight.SemiBold),
    labelSmall = TextStyle(fontSize = 13.sp, lineHeight = 18.sp)
)
internal val AmountStyle = TextStyle(fontSize = 34.sp, lineHeight = 40.sp, fontWeight = FontWeight.Bold)

internal fun badgeColors(tone: String?) = when (tone) {
    "success" -> Color(0xFFDCFCE7) to Color(0xFF14532D)
    "warning" -> Color(0xFFFEF3C7) to Color(0xFF78350F)
    "error" -> Color(0xFFFEE2E2) to Color(0xFF7F1D1D)
    else -> Color(0xFFE8ECEA) to Color(0xFF33433E)
}

@Composable
internal fun RentalTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = palette, typography = type, content = content)
}

@Composable
internal fun ActionButton(
    label: String, variant: String? = null, enabled: Boolean = true,
    modifier: Modifier = Modifier.fillMaxWidth(), click: () -> Unit
) {
    val size = modifier.heightIn(min = ButtonHeight)
    if (variant == "secondary" || variant == "danger_outline") {
        val danger = variant == "danger_outline"
        val error = MaterialTheme.colorScheme.error
        val colors = if (danger) ButtonDefaults.outlinedButtonColors(contentColor = error)
        else ButtonDefaults.outlinedButtonColors()
        OutlinedButton(click, size, enabled, shape = FieldShape,
            border = BorderStroke(1.dp, if (danger) error else FieldBorder), colors = colors) {
            Text(label)
        }
    } else {
        val colors = if (variant == "danger") ButtonDefaults.buttonColors(
            containerColor = MaterialTheme.colorScheme.error, contentColor = MaterialTheme.colorScheme.onError
        ) else ButtonDefaults.buttonColors()
        Button(click, size, enabled, shape = FieldShape, colors = colors) { Text(label) }
    }
}
