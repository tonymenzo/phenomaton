// No console window on Windows release builds (there is no Windows build yet).
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    phenomaton_app_lib::run()
}
