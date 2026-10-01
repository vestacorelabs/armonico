pluginManagement {
    repositories {
        google()
        maven("https://maven-central.storage-download.googleapis.com/maven2")     // as below
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        // Google's copy of Maven Central first: Maven Central itself often answers "too many requests"
        maven("https://maven-central.storage-download.googleapis.com/maven2")
        mavenCentral()
        // the ADB protocol for the watch's install (WatchInstall.kt), and nothing else from there
        maven("https://jitpack.io") { content { includeGroupByRegex("com\\.github\\.MuntashirAkon.*") } }
    }
}
rootProject.name = "Armonico"
include(":app")
include(":wear")    // the watch app (Wear OS), the same package name and key as the phone app
