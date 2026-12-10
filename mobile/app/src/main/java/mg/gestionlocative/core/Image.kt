package mg.gestionlocative.core

internal const val PhotoMaxSide = 1600
internal const val PhotoQuality = 80

internal fun photoSampleSize(width: Int, height: Int, max: Int = PhotoMaxSide): Int {
    var sample = 1
    while (maxOf(width, height) / (sample * 2) >= max) sample *= 2
    return sample
}
