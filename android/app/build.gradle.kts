plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.pcagent.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.pcagent.app"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    // Сканер QR-кодов от Google Play Services: без разрешения на камеру, работает на любом телефоне с Google
    implementation("com.google.android.gms:play-services-code-scanner:16.1.0")
}
