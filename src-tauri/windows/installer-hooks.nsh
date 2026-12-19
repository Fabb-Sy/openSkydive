; Hooks into the NSIS installer that Tauri builds (bundle.windows.nsis.installerHooks in tauri.conf.json).
;
; Uninstalling removes the webview's own data (EBWebView, about 30 MB in %LOCALAPPDATA%\<bundle id>), which only
; this app uses. Tauri's uninstaller removes it only when "Delete the application data" is ticked, together with
; the run logs. The in-app update runs no uninstaller, and the uninstaller gets /UPDATE only from an update, so the
; check below keeps it there.
;
; What stays, as the README and docs/local-model.md say: the run logs in %APPDATA%\<bundle id>, the PyTorch a person
; added to the app's bridge folder, and the local model's files in the Hugging Face cache.
!macro NSIS_HOOK_POSTUNINSTALL
  ${If} $UpdateMode <> 1
    SetShellVarContext current
    RMDir /r "$LOCALAPPDATA\${BUNDLEID}\EBWebView"
    RMDir "$LOCALAPPDATA\${BUNDLEID}"
  ${EndIf}
!macroend
