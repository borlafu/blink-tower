plugins {
    id("com.android.application")
}

android {
    namespace = "blinktower.app"
    compileSdk = 37

    defaultConfig {
        applicationId = "io.github.borlafu.blinktower"
        minSdk = 28
        targetSdk = 36
        versionCode = 1
        versionName = "0.1"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        ndk {
            // Real phones by default. CI passes x86_64 for its emulated phone.
            abiFilters += providers.gradleProperty("abi").getOrElse("arm64-v8a")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    lint {
        textReport = true
    }
    packaging {
        // Compressed in the APK, which makes the download about half the size.
        jniLibs.useLegacyPackaging = true
    }
}

dependencies {
    implementation(project(":core"))
    implementation("org.opencv:opencv:4.13.0")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
}
