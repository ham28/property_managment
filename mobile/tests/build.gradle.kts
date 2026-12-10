plugins {
    kotlin("jvm")
}

dependencies {
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.9.0")
}

kotlin.sourceSets.main {
    kotlin.srcDir("../app/src/main/java")
    kotlin.include("mg/gestionlocative/core/Storage.kt", "mg/gestionlocative/core/Image.kt",
        "mg/gestionlocative/sdui/Schema.kt", "mg/gestionlocative/UnitTests.kt")
}

val unitTest by tasks.registering(JavaExec::class) {
    classpath = sourceSets.main.get().runtimeClasspath
    mainClass.set("mg.gestionlocative.UnitTestsKt")
}

tasks.check { dependsOn(unitTest) }
