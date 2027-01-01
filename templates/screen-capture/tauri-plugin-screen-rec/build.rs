fn main() {
    tauri_plugin::Builder::new(&["start", "stop", "register_listener", "registerListener", "remove_listener"])
        .android_path("android")
        .build();
}
