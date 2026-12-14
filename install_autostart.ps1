# Регистрирует задачу планировщика "Karaoke server": при входе пользователя в Windows без окна стартует
# приложение со значком в трее (serve_hidden.ps1 → python -m karaoke control), а оно запускает веб-сервер,
# следит за ним и показывает окно панели. Плюс ярлыки «Cat RaOke» на рабочем столе и в меню «Пуск».
# Запуск:   powershell -ExecutionPolicy Bypass -File install_autostart.ps1
# Удалить:  Unregister-ScheduledTask -TaskName "Karaoke server" -Confirm:$false
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$action = New-ScheduledTaskAction -Execute $ps `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$root\serve_hidden.ps1`"" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$trigger.Delay = "PT15S"   # дать сети подняться
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)   # если и супервизор упадёт — планировщик поднимет заново
Register-ScheduledTask -TaskName "Karaoke server" -Action $action -Trigger $trigger -Settings $settings `
    -Description "Караоке: приложение в трее + веб-сервер ($root)" -Force | Out-Null
Write-Host "Задача 'Karaoke server' зарегистрирована: старт при входе пользователя $env:USERNAME (через 15 с). Панель — значок 🎤 у часов."

# Ярлыки «Cat RaOke»: запущено — открывают панель, нет — запускают задачу и открывают панель (python -m karaoke open).
# Сохраняем под временным именем и переименовываем (WScript.Shell не сохраняет кириллические имена).
$sh = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    $tmp = Join-Path $dir 'karaoke-tmp.lnk'
    $l = $sh.CreateShortcut($tmp)
    $l.TargetPath = "$root\.venv\Scripts\pythonw.exe"
    $l.Arguments = '-m karaoke open'
    $l.WorkingDirectory = $root
    $l.IconLocation = "$root\karaoke\control\static\karaoke.ico,0"
    $l.Save()
    Move-Item -LiteralPath $tmp -Destination (Join-Path $dir 'Cat RaOke.lnk') -Force
    $old = Join-Path $dir 'Караоке.lnk'   # прежнее имя, до Cat RaOke
    if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old }
}
Write-Host "Ярлыки «Cat RaOke» созданы на рабочем столе и в меню «Пуск»."
