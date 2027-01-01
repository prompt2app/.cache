package dev.prompt2app.screenrec

import android.Manifest
import android.app.Activity
import android.content.Context
import android.media.projection.MediaProjectionConfig
import android.media.projection.MediaProjectionManager
import android.os.Build
import androidx.activity.result.ActivityResult
import app.tauri.PermissionState
import app.tauri.annotation.ActivityCallback
import app.tauri.annotation.Command
import app.tauri.annotation.InvokeArg
import app.tauri.annotation.Permission
import app.tauri.annotation.PermissionCallback
import app.tauri.annotation.TauriPlugin
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin

@InvokeArg
class StartArgs {
    /** What the phone plays (Android 10+; apps such as music services can forbid it, then that part is silent). */
    var sound = true
    var mic = false
    /** Also put the finished video into the phone's gallery (Android 10+). */
    var gallery = true
}

/** start {sound, mic, gallery} · stop → {path} · event "ended" {path, error}, also when the user ends it from the status bar. */
@TauriPlugin(
    permissions = [
        Permission(strings = [Manifest.permission.RECORD_AUDIO], alias = "audio"),
        Permission(strings = [Manifest.permission.POST_NOTIFICATIONS], alias = "notify"),
    ],
)
class ScreenRecPlugin(private val activity: Activity) : Plugin(activity) {
    private var last: JSObject? = null
    private var stopping: Invoke? = null

    @Command
    fun start(invoke: Invoke) {
        val a = invoke.parseArgs(StartArgs::class.java)
        if (ScreenRecordService.running) return invoke.reject("正在录屏")
        if (a.sound && Build.VERSION.SDK_INT < 29) return invoke.reject("录手机里的声音需要 Android 10 或更新的系统")
        val ask = mutableListOf<String>()
        if ((a.sound || a.mic) && getPermissionState("audio") != PermissionState.GRANTED) ask += "audio"
        if (Build.VERSION.SDK_INT >= 33 && getPermissionState("notify") != PermissionState.GRANTED) ask += "notify"
        if (ask.isEmpty()) consent(invoke) else requestPermissionForAliases(ask.toTypedArray(), invoke, "onPermissions")
    }

    @PermissionCallback
    fun onPermissions(invoke: Invoke) {
        val a = invoke.parseArgs(StartArgs::class.java)
        // Without the notification permission it records all the same.
        if ((a.sound || a.mic) && getPermissionState("audio") != PermissionState.GRANTED) {
            return invoke.reject("没有录音权限：请在系统设置的应用权限里打开「麦克风」，或选择不录声音")
        }
        consent(invoke)
    }

    private fun consent(invoke: Invoke) {
        val m = activity.getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        // Since Android 14 the question offers 「一个应用」 first, and that recording stops showing anything outside that app.
        val ask = if (Build.VERSION.SDK_INT >= 34) m.createScreenCaptureIntent(MediaProjectionConfig.createConfigForDefaultDisplay())
        else m.createScreenCaptureIntent()
        startActivityForResult(invoke, ask, "onConsent")
    }

    @ActivityCallback
    fun onConsent(invoke: Invoke, result: ActivityResult) {
        val data = result.data
        if (result.resultCode != Activity.RESULT_OK || data == null) return invoke.reject("没有允许录屏")
        val a = invoke.parseArgs(StartArgs::class.java)
        last = null
        ScreenRecordService.start(
            activity, result.resultCode, data, a.sound, a.mic, a.gallery,
            onStarted = { error -> if (error == null) invoke.resolve() else invoke.reject(error) },
            onEnded = { path, error ->
                val r = JSObject().apply { put("path", path); put("error", error) }
                last = r
                stopping?.let { finish(it, r) }
                stopping = null
                trigger("ended", r)
            },
        )
    }

    @Command
    fun stop(invoke: Invoke) {
        if (ScreenRecordService.running) {
            stopping = invoke
            ScreenRecordService.stop()
        } else {
            last?.let { finish(invoke, it) } ?: invoke.reject("没有在录屏")
        }
    }

    private fun finish(invoke: Invoke, r: JSObject) {
        if (r.isNull("error")) invoke.resolve(r) else invoke.reject(r.getString("error"))
    }
}
