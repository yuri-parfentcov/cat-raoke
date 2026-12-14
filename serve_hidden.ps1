# Держит запущенным приложение караоке со значком в трее (используется задачей планировщика "Karaoke server").
# Приложение (python -m karaoke control) само запускает веб-сервер, перезапускает его при падении, даёт меню
# «Запустить / Остановить» и окно панели.
# «Выход» в меню значка завершает его с кодом 0 — тогда и этот цикл заканчивается.
# Окна нет (задача запускает powershell -WindowStyle Hidden). Логи: work\serve.log и work\serve.*.log (сервер),
# work\control.*.log (приложение). Если оно упало — перезапуск через 5 с, работающий сервер подхватывается.
try { [Console]::TreatControlCAsInput = $true } catch { }   # Ctrl+C / закрытие консоли не должны убивать супервизор
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\work" | Out-Null
$log = "$root\work\serve.log"
while ($true) {
    Add-Content -Path $log -Value "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] karaoke tray app starting"
    $p = Start-Process -FilePath "$root\.venv\Scripts\python.exe" -ArgumentList "-m","karaoke","control" `
        -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput "$root\work\control.out.log" `
        -RedirectStandardError "$root\work\control.err.log" -PassThru
    $p.WaitForExit()
    if ($p.ExitCode -eq 0) {   # «Выход» в меню значка (или уже запущено): не перезапускать
        Add-Content -Path $log -Value "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] karaoke tray app closed by the user"
        break
    }
    Add-Content -Path $log -Value "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] karaoke tray app exited with code $($p.ExitCode); restarting in 5 s"
    Start-Sleep 5
}
