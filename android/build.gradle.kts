allprojects {
    repositories {
        google()
        mavenCentral()
    }
}

val newBuildDir: Directory =
    rootProject.layout.buildDirectory
        .dir("../../build")
        .get()
rootProject.layout.buildDirectory.value(newBuildDir)

subprojects {
    val newSubprojectBuildDir: Directory = newBuildDir.dir(project.name)
    project.layout.buildDirectory.value(newSubprojectBuildDir)
}
subprojects {
    project.evaluationDependsOn(":app")
}

// AGP 9+: compileSdk < 35 kalan ucuncu parti Flutter eklentilerini (orn. reactive_ble_mobile: 33) 35'e yukseltir.
subprojects {
    plugins.withId("com.android.library") {
        val components = extensions.findByName("androidComponents") ?: return@withId
        val finalizeDsl = components.javaClass.methods.firstOrNull {
            it.name == "finalizeDsl" && it.parameterCount == 1 && it.parameterTypes[0] == org.gradle.api.Action::class.java
        }
        finalizeDsl?.invoke(components, object : org.gradle.api.Action<Any> {
            override fun execute(ext: Any) {
                val getSdk = ext.javaClass.methods.firstOrNull { it.name == "getCompileSdk" && it.parameterCount == 0 }
                val setSdk = ext.javaClass.methods.firstOrNull {
                    it.name == "setCompileSdk" && it.parameterCount == 1 &&
                        (it.parameterTypes[0] == Int::class.java || it.parameterTypes[0] == java.lang.Integer::class.java)
                }
                val current = (getSdk?.invoke(ext) as? Number)?.toInt() ?: 0
                if (current in 1..34 && setSdk != null) {
                    setSdk.invoke(ext, 35)
                }
            }
        })
    }
}

tasks.register<Delete>("clean") {
    delete(rootProject.layout.buildDirectory)
}
