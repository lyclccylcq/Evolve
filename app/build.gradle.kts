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

// 打包进 App 的服务器地址，放在 server.properties（不提交到 git）：
//   evolve.serverUrl   正式包内置的服务器（必须是 https）
//   evolve.debugServerUrl / evolve.debugToken   调试包用的服务器和口令（可选），
//                      不填时用 serverUrl，再没有就是模拟器访问电脑的 http://10.0.2.2:8000
// 正式包不内置口令：每个人用自己的口令（./deploy/user.sh add <名字>），第一次打开时填写
val serverProps = localProperties("server.properties")
val releaseServerUrl = serverProps.getProperty("evolve.serverUrl", "").trim()
val debugServerUrl = serverProps.getProperty("evolve.debugServerUrl")?.trim()
    ?: releaseServerUrl.ifEmpty { "http://10.0.2.2:8000" }
val debugToken = serverProps.getProperty("evolve.debugToken")?.trim()
    ?: serverProps.getProperty("evolve.token", "").trim()

android {
    namespace = "com.example.evolve"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.example.evolve"
        minSdk = 24
        targetSdk = 36
        versionCode = 41
        versionName = "1.38"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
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
        debug {
            buildConfigField("String", "DEFAULT_SERVER_URL", "\"$debugServerUrl\"")
            buildConfigField("String", "DEFAULT_TOKEN", "\"$debugToken\"")
            // 调试时可以连本地的 http 后端
            manifestPlaceholders["usesCleartextTraffic"] = "true"
        }
        release {
            buildConfigField("String", "DEFAULT_SERVER_URL", "\"$releaseServerUrl\"")
            buildConfigField("String", "DEFAULT_TOKEN", "\"\"")
            manifestPlaceholders["usesCleartextTraffic"] = "false"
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

// 正式包必须内置 https 的服务器地址，避免打出连不上或走明文的安装包
tasks.matching { it.name == "preReleaseBuild" }.configureEach {
    doFirst {
        require(releaseServerUrl.startsWith("https://")) {
            "打正式包需要在项目根目录的 server.properties 里设置 evolve.serverUrl=https://<服务器地址>"
        }
    }
}

dependencies {

    implementation(libs.appcompat)
    implementation(libs.material)
    implementation(libs.recyclerview)
    implementation(libs.swiperefreshlayout)
    implementation(libs.retrofit)
    implementation(libs.okhttp)
    implementation(libs.okio)
    implementation(libs.retrofit.gson)
    testImplementation(libs.junit)
    androidTestImplementation(libs.ext.junit)
    androidTestImplementation(libs.espresso.core)
}
