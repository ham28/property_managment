package mg.gestionlocative.sdui

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.unit.dp

private fun vector(name: String, path: String) = ImageVector.Builder(name, 24.dp, 24.dp, 24f, 24f)
    .addPath(PathParser().parsePathString(path).toNodes(), stroke = SolidColor(Color.Black), strokeLineWidth = 1.8f,
        strokeLineCap = StrokeCap.Round, strokeLineJoin = StrokeJoin.Round)
    .build()

private val icons = mapOf(
    "home" to vector("Accueil", "M3 10L12 3L21 10M5 9V21H10V15H14V21H19V9"),
    "building" to vector("Bâtiment", "M4 21H20M6 21V3H18V21M9 7H10M14 7H15M9 11H10M14 11H15M10 21V16H14V21"),
    "user" to vector("Compte", "M16 7A4 4 0 1 1 8 7A4 4 0 1 1 16 7M4 21V19C4 12 20 12 20 19V21"),
    "file" to vector("Document", "M6 3H14L19 8V21H6ZM14 3V8H19M9 12H16M9 16H16"),
    "money" to vector("Paiement", "M3 6H21V18H3ZM8 9H6V11M16 15H18V13M14 12A2 2 0 1 1 10 12A2 2 0 1 1 14 12"),
    "camera" to vector("Photo", "M3 7H7L9 4H15L17 7H21V20H3ZM15 13A3 3 0 1 1 9 13A3 3 0 1 1 15 13"),
    "plus" to vector("Ajouter", "M12 5V19M5 12H19"),
    "check" to vector("Valider", "M5 12L10 17L19 7"),
    "chevron" to vector("Chevron", "M9 6L15 12L9 18"),
    "chart" to vector("Graphique", "M4 20H21M6 16V10M12 16V4M18 16V7"),
    "warning" to vector("Attention", "M12 3L22 20H2ZM12 9V13M12 16V16.2"),
    "eye" to vector("Afficher", "M2 12Q12 -1 22 12Q12 25 2 12ZM15 12A3 3 0 1 1 9 12A3 3 0 1 1 15 12"),
    "eye-off" to vector("Masquer", "M3 3L21 21M2 12Q5 8 8 7M11 6Q17 5 22 12Q20 15 17 17M14 18Q8 20 2 12")
)

internal fun icon(name: String?) = icons[name]
