fn main() {
    // include_image! embeds these at compile time without telling cargo to watch them.
    println!("cargo:rerun-if-changed=icons");
    tauri_build::build()
}
