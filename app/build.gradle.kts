import java.util.Properties

plugins {
    alias(libs.plugins.android.application)
}

fun localProperties(name: String) = Properties().apply {
    val file = rootProject.file(name)
    if (file.exists()) file.inputStream().use { load(it) }
}

// 发布签名信息放在项目根目录的 keystore.properties（不提交到 git）
val keystoreProps = localProperties("keystore.properties")

// 打包进 App 的默认服务器地址和口令，放在 server.properties（不提交到 git）
val serverProps = localProperties("server.properties")

android {
    namespace = "com.example.evolve"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.example.evolve"
        minSdk = 24
        targetSdk = 36
        versionCode = 10
        versionName = "1.8.1"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"

        buildConfigField("String", "DEFAULT_SERVER_URL", "\"${serverProps.getProperty("evolve.serverUrl", "")}\"")
        buildConfigField("String", "DEFAULT_TOKEN", "\"${serverProps.getProperty("evolve.token", "")}\"")
    }

    signingConfigs {
        if (!keystoreProps.isEmpty) {
            create("release") {
                storeFile = rootProject.file(keystoreProps.getProperty("storeFile"))
                storePassword = keystoreProps.getProperty("storePassword")
                keyAlias = keystoreProps.getProperty("keyAlias")
                keyPassword = keystoreProps.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.findByName("release")
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }
    buildFeatures {
        viewBinding = true
        buildConfig = true
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
}

dependencies {

    implementation(libs.appcompat)
    implementation(libs.material)
    implementation(libs.recyclerview)
    implementation(libs.swiperefreshlayout)
    implementation(libs.retrofit)
    implementation(libs.retrofit.gson)
    testImplementation(libs.junit)
    androidTestImplementation(libs.ext.junit)
    androidTestImplementation(libs.espresso.core)
}