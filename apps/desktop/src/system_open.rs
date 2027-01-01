//! Hand a folder or a provider's key page to the operating system.
use std::ffi::OsStr;

use crate::{ipc_error::IpcError, trusted};

/// Open with the system's default application, outside the WebView.
pub fn open(target: impl AsRef<OsStr>) -> std::io::Result<()> {
    #[cfg(windows)]
    let mut command = std::process::Command::new("explorer.exe");
    #[cfg(target_os = "macos")]
    let mut command = std::process::Command::new("open");
    #[cfg(not(any(windows, target_os = "macos")))]
    let mut command = std::process::Command::new("xdg-open");
    command.arg(target).spawn().map(drop)
}

/// The page names a provider; only these addresses can ever reach the browser.
fn console_url(provider: &str) -> Option<&'static str> {
    Some(match provider {
        "deepseek" => "https://platform.deepseek.com/api_keys",
        "openai" => "https://platform.openai.com/api-keys",
        "gemini" => "https://aistudio.google.com/apikey",
        "openrouter" => "https://openrouter.ai/settings/keys",
        "opencode-go" => "https://opencode.ai/auth",
        "orcarouter" => "https://www.orcarouter.ai/console",
        "xindu" => "https://xindu.xyz",
        _ => return None,
    })
}

#[tauri::command]
pub async fn desktop_open_provider_console(
    window: tauri::WebviewWindow,
    provider: String,
) -> Result<(), IpcError> {
    let url = console_url(&provider)
        .filter(|_| window.label() == "main" && window.url().is_ok_and(|url| trusted(&url)))
        .ok_or("This provider page is unavailable.")?;
    tauri::async_runtime::spawn_blocking(move || open(url))
        .await
        .ok()
        .and_then(Result::ok)
        .ok_or_else(|| "Cannot open the system browser.".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_listed_providers_resolve_to_a_fixed_https_page() {
        for provider in [
            "deepseek",
            "openai",
            "gemini",
            "openrouter",
            "opencode-go",
            "orcarouter",
            "xindu",
        ] {
            let url = tauri::Url::parse(console_url(provider).unwrap()).unwrap();
            assert_eq!(url.scheme(), "https");
            assert!(url.query().is_none());
        }
        assert_eq!(console_url("xindu"), Some("https://xindu.xyz"));
        for provider in [
            "",
            "ollama",
            "https://evil.example/",
            "file:///etc/passwd",
            "--help",
        ] {
            assert!(console_url(provider).is_none());
        }
    }
}
