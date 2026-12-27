<#
.SYNOPSIS
    Сборка бинарников и оффлайн-пакета установщика NoiraLimai v5.0.
#>
param(
    [switch]$SkipAppPayloadCopy,
    [switch]$SkipWheelsDownload,
    [switch]$CreateBundleZip
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Path $PSScriptRoot -Parent
$payload = Join-Path $PSScriptRoot 'payload'
$csc = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$ico = Join-Path $root 'Assistant\nl_assistant.ico'

if (-not (Test-Path -LiteralPath $csc)) {
    throw "Не найден компилятор C#: $csc"
}

$launcherOut = Join-Path $root 'Assistant\NoiraLimai.exe'
$launcherSrc = Join-Path $root 'Assistant\NoiraLimai_Launcher.cs'
$launcherManifest = Join-Path $root 'Assistant\NoiraLimai_Launcher.manifest'
$setupOut = Join-Path $root 'NoiraLimai_Setup.exe'
$setupSrc = Join-Path $PSScriptRoot 'NoiraLimai_Setup.cs'

Write-Host "=== 1. Компиляция Assistant\NoiraLimai.exe ===" -ForegroundColor Cyan
& $csc /nologo /target:winexe /platform:x64 /optimize+ "/win32icon:$ico" "/win32manifest:$launcherManifest" "/out:$launcherOut" /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.dll "$launcherSrc"
if ($LASTEXITCODE -ne 0) { throw "Ошибка сборки NoiraLimai.exe" }

Write-Host "=== 2. Компиляция NoiraLimai_Setup.exe ===" -ForegroundColor Cyan
& $csc /nologo /target:winexe /platform:x64 /optimize+ "/win32icon:$ico" "/out:$setupOut" /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.dll "$setupSrc"
if ($LASTEXITCODE -ne 0) { throw "Ошибка сборки NoiraLimai_Setup.exe" }

if (-not $SkipAppPayloadCopy) {
    Write-Host "=== 3. Подготовка чистого шаблона приложения в installer\payload\app ===" -ForegroundColor Cyan
    $appOut = Join-Path $payload 'app'
    if (Test-Path -LiteralPath $appOut) { Remove-Item -LiteralPath $appOut -Recurse -Force }
    New-Item -ItemType Directory -Path $appOut -Force | Out-Null

    $skipDirs = @('__pycache__', '.git', '.pytest_cache', '.ruff_cache', '.venv', '.venv_tts', 'venv', 'data', 'tts_cache', 'music_cache', 'voices', 'models', 'tools', 'installer', 'Clips', 'downloaded_youtube', 'browser_profiles', 'generated_images', 'generated_videos')
    $skipFiles = @('.env', 'assistant_settings.json', 'config.json', 'integrations_config.json', 'yandex_music_config.json', 'scenarios.json', 'todo_tasks.json', 'app_index.json', 'custom_commands.json', 'auto_profiles.json', 'local_playlists.json', 'gmail_seen_ids.json', 'chat_history.json', 'discord_config.json', 'authorized_users.json', 'voice_config.json', 'playlists.json', 'bot_control_bridge.json', 'discord_incoming.json', 'discord_outgoing.json', 'discord_activity.json', 'bot_config.json', 'control_bridge.json', 'antigravity_bridge.json', 'dialog_bridge.json', 'tg_incoming.json', 'tg_responses.json', 'telegram_activity.json', 'startup_debug.txt', '@automationlog.txt')

    Get-ChildItem -LiteralPath $root -Recurse -Force -File | ForEach-Object {
        $full = $_.FullName
        $rel = $full.Substring($root.Length).TrimStart('\')
        $parts = $rel.Split('\')
        foreach ($p in $parts) {
            if ($skipDirs -contains $p) { return }
        }
        $lowName = $_.Name.ToLowerInvariant()
        if ($lowName -match '\.(log|session|session-journal|pyc|lnk)$' -or $lowName -like '*.log.*') { return }
        if ($lowName -like '*.env' -and $lowName -ne '.env.example') { return }
        if ($skipFiles -contains $lowName) { return }
        if ($rel -eq 'NoiraLimai_Setup.exe') { return }

        $dstFile = Join-Path $appOut $rel
        $dstDir = Split-Path -Path $dstFile -Parent
        if (-not (Test-Path -LiteralPath $dstDir)) { New-Item -ItemType Directory -Path $dstDir -Force | Out-Null }
        Copy-Item -LiteralPath $full -Destination $dstFile -Force
    }
    Write-Host "Шаблон приложения готов: $appOut" -ForegroundColor Green
}

if (-not $SkipWheelsDownload) {
    $py314 = $null
    foreach ($cand in @(
        'C:\Python314\python.exe',
        (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python314\python.exe')
    )) {
        if (Test-Path -LiteralPath $cand) { $py314 = $cand; break }
    }
    if ($py314) {
        Write-Host "=== 4. Обновление локального кэша пакетов (.whl) через Tsinghua PyPI ===" -ForegroundColor Cyan
        New-Item -ItemType Directory -Path (Join-Path $payload 'wheels'), (Join-Path $payload 'wheels_tts') -Force | Out-Null
        & $py314 -m pip download -r (Join-Path $root 'requirements.txt') -d (Join-Path $payload 'wheels') -i https://pypi.tuna.tsinghua.edu.cn/simple/ --trusted-host pypi.tuna.tsinghua.edu.cn
        & $py314 -m pip download -r (Join-Path $root 'requirements-tts.txt') -d (Join-Path $payload 'wheels_tts') -i https://pypi.tuna.tsinghua.edu.cn/simple/ --trusted-host pypi.tuna.tsinghua.edu.cn
    }
}

if ($CreateBundleZip) {
    Write-Host "=== 5. Упаковка переносимого архива установщика ===" -ForegroundColor Cyan
    $distDir = Join-Path $PSScriptRoot 'dist'
    New-Item -ItemType Directory -Path $distDir -Force | Out-Null
    $zipPath = Join-Path $distDir 'NoiraLimai_v5.0_Installer_Bundle.zip'
    if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [System.IO.Compression.ZipFile]::Open($zipPath, [System.IO.Compression.ZipArchiveMode]::Create)
    try {
        [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, (Join-Path $root 'NoiraLimai_Setup.exe'), 'NoiraLimai_Setup.exe', [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
        [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, (Join-Path $root 'README.md'), 'README.md', [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
        Get-ChildItem -LiteralPath $payload -Recurse -File | ForEach-Object {
            $rel = $_.FullName.Substring($PSScriptRoot.Length).TrimStart('\')
            $entryRel = ('installer\' + $rel).Replace('\', '/')
            [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $_.FullName, $entryRel, [System.IO.Compression.CompressionLevel]::Fastest) | Out-Null
        }
    } finally {
        $zip.Dispose()
    }
    Write-Host "Архив создан: $zipPath" -ForegroundColor Green
}

Write-Host "Готово!" -ForegroundColor Green
