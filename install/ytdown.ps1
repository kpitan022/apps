param(
    [string]$Version = "",
    [string]$File = "",
    [switch]$Check,
    [switch]$Status,
    [switch]$Uninstall,
    [switch]$DesktopShortcut,
    [switch]$NoShortcut,
    [switch]$Help
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# YtDown Windows installer / updater / uninstaller via Kpitan Apps (user-local, no admin required)
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Get-EnvOrDefault {
    param(
        [string]$Name,
        [string]$DefaultValue
    )
    $val = [Environment]::GetEnvironmentVariable($Name)
    if (-not [string]::IsNullOrWhiteSpace($val)) {
        return $val
    }
    return $DefaultValue
}

$PortalUrl = (Get-EnvOrDefault "YTDOWN_PORTAL_URL" "https://kpitan022.github.io/apps").TrimEnd("/")
$CatalogUrl = Get-EnvOrDefault "YTDOWN_CATALOG_URL" "$PortalUrl/apps.json"
$AppId = Get-EnvOrDefault "YTDOWN_APP_ID" "yt-down"
$Repo = Get-EnvOrDefault "YTDOWN_REPO" "kpitan022/apps"
$TagPrefix = Get-EnvOrDefault "YTDOWN_TAG_PREFIX" "yt-down-"
$DefaultInstallDir = if ($env:LOCALAPPDATA) {
    Join-Path $env:LOCALAPPDATA "Programs\YtDown"
} else {
    Join-Path $HOME "AppData\Local\Programs\YtDown"
}
$InstallDir = Get-EnvOrDefault "YTDOWN_INSTALL_DIR" $DefaultInstallDir
$VersionFile = Join-Path $InstallDir ".version"
$UninstallRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\YtDownPS"
$StartMenuDir = if ($env:APPDATA) {
    Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
} else {
    Join-Path $HOME "AppData\Roaming\Microsoft\Windows\Start Menu\Programs"
}
$StartMenuShortcut = Join-Path $StartMenuDir "YtDown.lnk"
$DesktopDir = [Environment]::GetFolderPath("Desktop")
$DesktopShortcutPath = if ($DesktopDir) { Join-Path $DesktopDir "YtDown.lnk" } else { "" }

if ([string]::IsNullOrWhiteSpace($Version)) {
    $Version = Get-EnvOrDefault "YTDOWN_VERSION" ""
}
if ([string]::IsNullOrWhiteSpace($File)) {
    $File = Get-EnvOrDefault "YTDOWN_LOCAL_FILE" ""
}

$Action = (Get-EnvOrDefault "YTDOWN_ACTION" "").ToLowerInvariant()
if ($Help -or $Action -eq "help") {
    $Mode = "help"
} elseif ($Uninstall -or $Action -eq "uninstall") {
    $Mode = "uninstall"
} elseif ($Check -or $Status -or $Action -eq "check" -or $Action -eq "status") {
    $Mode = "check"
} else {
    $Mode = "install"
}

function Show-Usage {
    @"
YtDown Windows installer & updater (user-local, no admin required)

Usage:
  irm https://kpitan022.github.io/apps/install/ytdown.ps1 | iex
  .\ytdown.ps1 [options]

Options:
  -Version <tag>     Install/update to a specific version or tag (e.g. v2.0.0-qa.6)
  -File <path>       Install/update from a local -windows-x64.zip archive (offline)
  -Check, -Status    Show installed version and latest Windows release
  -Uninstall         Remove YtDown binaries, shortcuts, and uninstall entry
  -DesktopShortcut   Also create a Desktop shortcut
  -NoShortcut        Skip creating Start Menu shortcut
  -Help              Show this help message

Environment overrides:
  YTDOWN_PORTAL_URL  Portal URL (default: https://kpitan022.github.io/apps)
  YTDOWN_CATALOG_URL apps.json URL (default: <portal>/apps.json)
  YTDOWN_REPO        GitHub releases repo (default: kpitan022/apps)
  YTDOWN_INSTALL_DIR Install directory (default: %LOCALAPPDATA%\Programs\YtDown)
  YTDOWN_VERSION     Target version/tag (useful when piping via irm | iex)
  YTDOWN_LOCAL_FILE  Local zip path (useful when piping via irm | iex)
  YTDOWN_ACTION      install | check | uninstall | help (useful with irm | iex)
"@ | Write-Output
}

function Fail-Install {
    param([string]$Message)
    throw "ERROR: $Message"
}

function Get-InstalledVersion {
    if (Test-Path -LiteralPath $VersionFile) {
        return (Get-Content -LiteralPath $VersionFile -Raw -Encoding UTF8).Trim()
    }
    return ""
}

function Normalize-VersionTag {
    param([string]$Raw)
    $clean = $Raw
    if ($clean.StartsWith($TagPrefix)) {
        $clean = $clean.Substring($TagPrefix.Length)
    }
    $clean = $clean.TrimStart("v")
    if (-not [string]::IsNullOrWhiteSpace($clean)) {
        return "v$clean"
    }
    return ""
}

function Parse-Sha256Sums {
    param([string]$Text)
    $map = @{}
    foreach ($line in ($Text -split "`r?`n")) {
        $trimmed = $line.Trim()
        if ([string]::IsNullOrWhiteSpace($trimmed) -or $trimmed.StartsWith("#")) {
            continue
        }
        $parts = $trimmed -split "\s+", 2
        if ($parts.Length -ne 2) {
            continue
        }
        $digest = $parts[0].Trim().ToLowerInvariant()
        $name = [System.IO.Path]::GetFileName($parts[1].Trim().TrimStart("*"))
        if ($digest -match "^[0-9a-f]{64}$" -and -not [string]::IsNullOrWhiteSpace($name)) {
            $map[$name] = $digest
        }
    }
    return $map
}

function Get-CatalogWindowsAsset {
    $data = Invoke-RestMethod -Uri $CatalogUrl -Method Get -Headers @{ "User-Agent" = "ytdown-win-installer/1.0" }
    $app = $null
    foreach ($entry in $data.apps) {
        if ($entry.id -eq $AppId) {
            $app = $entry
            break
        }
    }
    if ($null -eq $app) {
        Fail-Install "App '$AppId' not found in $CatalogUrl."
    }
    $desktop = $app.desktop
    if ($null -eq $desktop -or $null -eq $desktop.platforms) {
        Fail-Install "No desktop entries found for '$AppId' in $CatalogUrl."
    }
    $zipItem = $null
    foreach ($plat in $desktop.platforms) {
        if ($plat.os -eq "windows" -and ([string]$plat.asset) -like "*-windows-x64.zip") {
            $zipItem = $plat
            break
        }
    }
    if ($null -eq $zipItem) {
        Fail-Install "No Windows x64 ZIP entry found for '$AppId' in $CatalogUrl."
    }
    $rawVer = ""
    if ($zipItem.PSObject.Properties.Match("version").Count -gt 0 -and -not [string]::IsNullOrWhiteSpace([string]$zipItem.version)) {
        $rawVer = [string]$zipItem.version
    } else {
        $rawVer = [string]$desktop.version
    }
    $verTag = Normalize-VersionTag $rawVer
    if ([string]::IsNullOrWhiteSpace($verTag)) {
        $rawTag = if ($zipItem.PSObject.Properties.Match("release_tag").Count -gt 0 -and $zipItem.release_tag) {
            [string]$zipItem.release_tag
        } else {
            [string]$desktop.release_tag
        }
        $verTag = Normalize-VersionTag $rawTag
    }
    $sha = ""
    if ($zipItem.PSObject.Properties.Match("sha256").Count -gt 0 -and $zipItem.sha256) {
        $sha = ([string]$zipItem.sha256).Trim().ToLowerInvariant()
    }
    return [PSCustomObject]@{
        VersionTag = $verTag
        AssetName  = [string]$zipItem.asset
        AssetUrl   = [string]$zipItem.url
        Sha256     = $sha
        SumsUrl    = ""
    }
}

function Get-ReleaseWindowsAssetByVersion {
    param([string]$TargetVersion)
    $headers = @{
        "User-Agent" = "ytdown-win-installer/1.0"
        "Accept"     = "application/vnd.github+json"
    }
    $token = Get-EnvOrDefault "GITHUB_TOKEN" (Get-EnvOrDefault "GH_TOKEN" "")
    if (-not [string]::IsNullOrWhiteSpace($token)) {
        $headers["Authorization"] = "Bearer $token"
    }
    $apiUrl = "https://api.github.com/repos/$Repo/releases?per_page=40"
    $releases = Invoke-RestMethod -Uri $apiUrl -Method Get -Headers $headers
    $clean = $TargetVersion.Trim()
    if ($clean.StartsWith($TagPrefix)) {
        $clean = $clean.Substring($TagPrefix.Length)
    }
    $norm = $clean.TrimStart("v")
    $candidates = @($TargetVersion.Trim(), $norm, "v$norm", "$TagPrefix$norm", "${TagPrefix}v$norm")

    foreach ($rel in $releases) {
        $tag = [string]$rel.tag_name
        if ($candidates -notcontains $tag) {
            continue
        }
        $zipAsset = $null
        $sumsAsset = $null
        foreach ($asset in $rel.assets) {
            $name = [string]$asset.name
            if ($name -like "*-windows-x64.zip") {
                $zipAsset = $asset
            } elseif ($name -eq "SHA256SUMS.txt") {
                $sumsAsset = $asset
            }
        }
        if ($null -eq $zipAsset) {
            Fail-Install "Release '$tag' does not contain a -windows-x64.zip asset."
        }
        $sumsUrl = if ($null -ne $sumsAsset) { [string]$sumsAsset.browser_download_url } else { "" }
        return [PSCustomObject]@{
            VersionTag = Normalize-VersionTag $tag
            AssetName  = [string]$zipAsset.name
            AssetUrl   = [string]$zipAsset.browser_download_url
            Sha256     = ""
            SumsUrl    = $sumsUrl
        }
    }
    Fail-Install "Release '$TargetVersion' with Windows x64 ZIP not found in $Repo."
}

function Create-Shortcut {
    param(
        [string]$LinkPath,
        [string]$TargetExe,
        [string]$WorkingDir
    )
    $parent = Split-Path -Path $LinkPath -Parent
    if (-not [string]::IsNullOrWhiteSpace($parent) -and -not (Test-Path -LiteralPath $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($LinkPath)
    $shortcut.TargetPath = $TargetExe
    $shortcut.WorkingDirectory = $WorkingDir
    $shortcut.IconLocation = "$TargetExe,0"
    $shortcut.Description = "YtDown - YouTube video and audio downloader"
    $shortcut.Save()
}

function Remove-InstalledShortcutsAndReg {
    if (Test-Path -LiteralPath $StartMenuShortcut) {
        Remove-Item -LiteralPath $StartMenuShortcut -Force -ErrorAction SilentlyContinue
    }
    if (-not [string]::IsNullOrWhiteSpace($DesktopShortcutPath) -and (Test-Path -LiteralPath $DesktopShortcutPath)) {
        Remove-Item -LiteralPath $DesktopShortcutPath -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $UninstallRegPath) {
        Remove-Item -LiteralPath $UninstallRegPath -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Register-UninstallEntry {
    param(
        [string]$DisplayVersion,
        [string]$TargetExe
    )
    $parent = Split-Path -Path $UninstallRegPath -Parent
    if (-not (Test-Path -LiteralPath $parent)) {
        New-Item -Path $parent -Force | Out-Null
    }
    if (-not (Test-Path -LiteralPath $UninstallRegPath)) {
        New-Item -Path $UninstallRegPath -Force | Out-Null
    }
    $uninstallCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -Command `"& { `$env:YTDOWN_ACTION='uninstall'; irm '$PortalUrl/install/ytdown.ps1' | iex }`""
    $cleanVer = $DisplayVersion.TrimStart("v")
    Set-ItemProperty -Path $UninstallRegPath -Name "DisplayName" -Value "YtDown (PowerShell)"
    Set-ItemProperty -Path $UninstallRegPath -Name "DisplayVersion" -Value $cleanVer
    Set-ItemProperty -Path $UninstallRegPath -Name "Publisher" -Value "Kpitan Apps"
    Set-ItemProperty -Path $UninstallRegPath -Name "InstallLocation" -Value $InstallDir
    Set-ItemProperty -Path $UninstallRegPath -Name "DisplayIcon" -Value "$TargetExe,0"
    Set-ItemProperty -Path $UninstallRegPath -Name "UninstallString" -Value $uninstallCmd
    Set-ItemProperty -Path $UninstallRegPath -Name "URLInfoAbout" -Value "$PortalUrl/"
    Set-ItemProperty -Path $UninstallRegPath -Name "NoModify" -Value 1 -Type DWord
    Set-ItemProperty -Path $UninstallRegPath -Name "NoRepair" -Value 1 -Type DWord
}

if ($Mode -eq "help") {
    Show-Usage
    exit 0
}

if ($Mode -eq "uninstall") {
    if (Test-Path -LiteralPath $InstallDir) {
        Remove-Item -LiteralPath $InstallDir -Recurse -Force
    }
    Remove-InstalledShortcutsAndReg
    Write-Output "YtDown uninstalled."
    Write-Output "Note: user preferences and history DB were preserved."
    exit 0
}

$OldVer = Get-InstalledVersion

if ($Mode -eq "check") {
    if (-not [string]::IsNullOrWhiteSpace($OldVer)) {
        Write-Output "Installed version: $OldVer"
    } else {
        Write-Output "Installed version: not installed"
    }
    if (-not [string]::IsNullOrWhiteSpace($Version)) {
        $info = Get-ReleaseWindowsAssetByVersion $Version
    } else {
        $info = Get-CatalogWindowsAsset
    }
    Write-Output "Latest Windows release: $($info.VersionTag) ($($info.AssetName))"
    if (-not [string]::IsNullOrWhiteSpace($OldVer) -and $OldVer -eq $info.VersionTag) {
        Write-Output "Status: up to date."
    } elseif (-not [string]::IsNullOrWhiteSpace($OldVer)) {
        Write-Output "Status: update available ($OldVer -> $($info.VersionTag))."
    } else {
        Write-Output "Status: ready to install."
    }
    exit 0
}

$TempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("ytdown-install-" + [Guid]::NewGuid().ToString("N"))
$BackupDir = ""
New-Item -ItemType Directory -Path $TempDir -Force | Out-Null

try {
    $ZipPath = ""
    $AssetName = ""
    $ResolvedVer = ""
    $ExpectedSha = ""

    if (-not [string]::IsNullOrWhiteSpace($File)) {
        if (-not (Test-Path -LiteralPath $File)) {
            Fail-Install "Local archive not found: $File"
        }
        $ZipPath = (Resolve-Path -LiteralPath $File).Path
        $AssetName = [System.IO.Path]::GetFileName($ZipPath)
        $ResolvedVer = if (-not [string]::IsNullOrWhiteSpace($Version)) { Normalize-VersionTag $Version } else { "local" }
        Write-Output "==> Installing YtDown ($ResolvedVer) from local file: $ZipPath"
    } else {
        if (-not [string]::IsNullOrWhiteSpace($Version)) {
            Write-Output "==> Looking up release '$Version' in $Repo..."
            $info = Get-ReleaseWindowsAssetByVersion $Version
        } else {
            Write-Output "==> Fetching latest Windows release from $CatalogUrl..."
            $info = Get-CatalogWindowsAsset
        }
        $AssetName = $info.AssetName
        $ResolvedVer = $info.VersionTag
        $ExpectedSha = $info.Sha256
        $ZipPath = Join-Path $TempDir $AssetName

        Write-Output "==> Downloading $AssetName ($ResolvedVer)..."
        Invoke-WebRequest -Uri $info.AssetUrl -OutFile $ZipPath -UseBasicParsing -Headers @{ "User-Agent" = "ytdown-win-installer/1.0" }

        if ([string]::IsNullOrWhiteSpace($ExpectedSha) -and -not [string]::IsNullOrWhiteSpace($info.SumsUrl)) {
            try {
                $sumsText = (Invoke-WebRequest -Uri $info.SumsUrl -UseBasicParsing -Headers @{ "User-Agent" = "ytdown-win-installer/1.0" }).Content
                $sumsMap = Parse-Sha256Sums ([string]$sumsText)
                if ($sumsMap.ContainsKey($AssetName)) {
                    $ExpectedSha = $sumsMap[$AssetName]
                }
            } catch {
                Write-Warning "Could not download SHA256SUMS.txt; skipping checksum verification."
            }
        }
    }

    if (-not [string]::IsNullOrWhiteSpace($ExpectedSha)) {
        Write-Output "==> Verifying SHA-256 checksum..."
        $actualSha = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actualSha -ne $ExpectedSha) {
            Fail-Install "SHA-256 mismatch for $AssetName (expected $ExpectedSha, got $actualSha)."
        }
    }

    $StageDir = Join-Path $TempDir "extract"
    Write-Output "==> Extracting $AssetName..."
    Expand-Archive -LiteralPath $ZipPath -DestinationPath $StageDir -Force

    $exeCandidate = Get-ChildItem -Path $StageDir -Filter "*.exe" -Recurse -File |
        Where-Object { $_.Name -notmatch "^(unins|vc_redist)" } |
        Select-Object -First 1
    if ($null -eq $exeCandidate) {
        Fail-Install "Could not locate YtDown executable inside $AssetName."
    }
    $PayloadRoot = $exeCandidate.DirectoryName
    $ExeName = $exeCandidate.Name

    $ParentDir = Split-Path -Path $InstallDir -Parent
    if (-not [string]::IsNullOrWhiteSpace($ParentDir) -and -not (Test-Path -LiteralPath $ParentDir)) {
        New-Item -ItemType Directory -Path $ParentDir -Force | Out-Null
    }

    if (Test-Path -LiteralPath $InstallDir) {
        $BackupDir = "$InstallDir.bak-" + [Guid]::NewGuid().ToString("N").Substring(0, 8)
        Move-Item -LiteralPath $InstallDir -Destination $BackupDir -Force
    }

    try {
        New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
        Copy-Item -Path (Join-Path $PayloadRoot "*") -Destination $InstallDir -Recurse -Force
        Set-Content -LiteralPath $VersionFile -Value $ResolvedVer -Encoding UTF8 -NoNewline
        if (-not [string]::IsNullOrWhiteSpace($BackupDir) -and (Test-Path -LiteralPath $BackupDir)) {
            Remove-Item -LiteralPath $BackupDir -Recurse -Force
            $BackupDir = ""
        }
    } catch {
        if (Test-Path -LiteralPath $InstallDir) {
            Remove-Item -LiteralPath $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
        }
        if (-not [string]::IsNullOrWhiteSpace($BackupDir) -and (Test-Path -LiteralPath $BackupDir)) {
            Move-Item -LiteralPath $BackupDir -Destination $InstallDir -Force
            $BackupDir = ""
        }
        throw
    }

    $InstalledExe = Join-Path $InstallDir $ExeName
    if (-not $NoShortcut) {
        Create-Shortcut -LinkPath $StartMenuShortcut -TargetExe $InstalledExe -WorkingDir $InstallDir
        if ($DesktopShortcut -and -not [string]::IsNullOrWhiteSpace($DesktopShortcutPath)) {
            Create-Shortcut -LinkPath $DesktopShortcutPath -TargetExe $InstalledExe -WorkingDir $InstallDir
        }
    }
    Register-UninstallEntry -DisplayVersion $ResolvedVer -TargetExe $InstalledExe

    Write-Output ""
    if (-not [string]::IsNullOrWhiteSpace($OldVer) -and $OldVer -ne $ResolvedVer) {
        Write-Output "YtDown updated: $OldVer -> $ResolvedVer"
    } else {
        Write-Output "YtDown $ResolvedVer installed."
    }
    Write-Output "Executable: $InstalledExe"
    Write-Output "To update later: irm $PortalUrl/install/ytdown.ps1 | iex"
    Write-Output "To uninstall:    `$env:YTDOWN_ACTION='uninstall'; irm $PortalUrl/install/ytdown.ps1 | iex"
} finally {
    if (Test-Path -LiteralPath $TempDir) {
        Remove-Item -LiteralPath $TempDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (-not [string]::IsNullOrWhiteSpace($BackupDir) -and (Test-Path -LiteralPath $BackupDir)) {
        Remove-Item -LiteralPath $BackupDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
