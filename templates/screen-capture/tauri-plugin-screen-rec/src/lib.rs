//! Screen recording on Android. The page calls the Kotlin side directly: `invoke("plugin:screen-rec|start", …)`.
use tauri::{Runtime, plugin::TauriPlugin};

pub fn init<R: Runtime>() -> TauriPlugin<R> {
    tauri::plugin::Builder::<R>::new("screen-rec")
        .setup(|_app, _api| {
            #[cfg(target_os = "android")]
            _api.register_android_plugin("dev.prompt2app.screenrec", "ScreenRecPlugin")?;
            Ok(())
        })
        .build()
}
