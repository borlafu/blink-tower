// Both are loaded here, so that the Android plugin compiles with this Kotlin version
// instead of the older one it brings along.
plugins {
    id("com.android.application") apply false
    id("org.jetbrains.kotlin.jvm") apply false
}
