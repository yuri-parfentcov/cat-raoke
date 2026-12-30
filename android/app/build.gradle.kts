import java.util.Properties

plugins {
    id("com.android.application")
}

// The release key lives next to the project (keystore/), so every build can update the installed app.
val keyProps = Properties().apply {
    val f = rootProject.file("keystore/keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "karaoke.mic"
    compileSdk {
        version = release(37) {
            minorApiLevel = 2
        }
    }

    defaultConfig {
        // the app's name for Android and Google Play: never change it again (the code stays in package karaoke.mic)
        applicationId = "es.zenrepublic.catraoke"
        minSdk = 24
        targetSdk = 37
        versionCode = 31
        versionName = "3.10"
    }

    signingConfigs {
        create("release") {
            storeFile = rootProject.file("keystore/karaoke-mic.jks")
            storePassword = keyProps.getProperty("password")
            keyAlias = "karaoke-mic"
            keyPassword = keyProps.getProperty("password")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            signingConfig = signingConfigs.getByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
}
