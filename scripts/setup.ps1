<#
.SYNOPSIS
  Sets up Meeting Assistant on this computer.

.DESCRIPTION
  -Role laptop : installs everything, creates a "Meeting Recorder" desktop shortcut,
                 and connects the meetings connector to Claude Desktop.
  -Role pc     : installs everything and connects the meetings connector to Claude
                 Desktop (no recorder shortcut).

  Run it from the project's permanent folder. If you move the folder, run it again.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Role laptop
#>
param(
    [Parameter(Mandatory = $true)][ValidateSet("laptop", "pc")][string]$Role,
    [string]$ConfigPath,          # override Claude Desktop config location (for testing)
    [switch]$NoShortcut           # skip creating the desktop shortcut
)
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$UvHome = Join-Path $env:USERPROFILE ".uv"
# Keep Python, the package cache and the virtual environment in short, normal paths:
# long project paths break DLL loading (Windows MAX_PATH) and sandboxed apps
# virtualize %APPDATA%.
$env:UV_PYTHON_INSTALL_DIR = Join-Path $UvHome "python"
$env:UV_CACHE_DIR = Join-Path $UvHome "cache"
$env:UV_PROJECT_ENVIRONMENT = Join-Path $UvHome "envs\meeting-assistant"
$VenvPython = Join-Path $env:UV_PROJECT_ENVIRONMENT "Scripts\python.exe"
$VenvPythonW = Join-Path $env:UV_PROJECT_ENVIRONMENT "Scripts\pythonw.exe"

function Find-Uv {
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $hit = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Recurse -Filter uv.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($hit) { return $hit.FullName }
    $hit = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
    if (Test-Path $hit) { return $hit }
    return $null
}

Write-Host "== Meeting Assistant setup ($Role) ==" -ForegroundColor Cyan
Write-Host "Project folder: $Repo"

# 1. uv (Python manager)
$Uv = Find-Uv
if (-not $Uv) {
    Write-Host "Installing uv..."
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        winget install --id astral-sh.uv -e --silent --accept-package-agreements
    } else {
        Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    }
    $Uv = Find-Uv
    if (-not $Uv) { throw "uv was installed but could not be found. Open a new PowerShell window and run this script again." }
}
Write-Host "uv: $Uv"

# 2. Python + dependencies
Write-Host "Installing Python and dependencies (first time takes a few minutes)..."
& $Uv sync --directory $Repo --no-dev
if ($LASTEXITCODE -ne 0) { throw "uv sync failed" }

# 3. Recorder shortcut (laptop)
if ($Role -eq "laptop" -and -not $NoShortcut) {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $lnk = Join-Path $desktop "Meeting Recorder.lnk"
    $shell = New-Object -ComObject WScript.Shell
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = $VenvPythonW
    $s.Arguments = "-m meeting_assistant.gui"
    $s.WorkingDirectory = $Repo
    $s.Description = "Record and transcribe a meeting"
    $s.Save()
    Write-Host "Created shortcut: $lnk"
}

# 4. Claude Desktop connector
if (-not $ConfigPath) {
    # Claude Desktop from the Microsoft Store keeps its config inside its package folder.
    $pkg = Get-ChildItem "$env:LOCALAPPDATA\Packages" -Directory -Filter "Claude_*" -ErrorAction SilentlyContinue |
        ForEach-Object { Join-Path $_.FullName "LocalCache\Roaming\Claude" } |
        Where-Object { Test-Path $_ } | Select-Object -First 1
    $dir = if ($pkg) { $pkg } else { Join-Path $env:APPDATA "Claude" }
    $ConfigPath = Join-Path $dir "claude_desktop_config.json"
}
New-Item -ItemType Directory -Force (Split-Path $ConfigPath) | Out-Null

if (Test-Path $ConfigPath) {
    $backup = "$ConfigPath.backup-$(Get-Date -Format yyyyMMdd-HHmmss)"
    Copy-Item $ConfigPath $backup
    Write-Host "Backed up Claude config to $backup"
    $raw = [IO.File]::ReadAllText($ConfigPath)
    $config = if ($raw.Trim()) { $raw | ConvertFrom-Json } else { New-Object PSObject }
} else {
    $config = New-Object PSObject
}
if (-not ($config.PSObject.Properties.Name -contains "mcpServers")) {
    $config | Add-Member -NotePropertyName mcpServers -NotePropertyValue (New-Object PSObject)
}
$entry = [PSCustomObject]@{
    command = $VenvPython
    args    = @("-m", "meeting_assistant.mcp_server")
}
if ($config.mcpServers.PSObject.Properties.Name -contains "meetings") {
    $config.mcpServers.meetings = $entry
} else {
    $config.mcpServers | Add-Member -NotePropertyName meetings -NotePropertyValue $entry
}
# UTF-8 without BOM: Windows PowerShell's -Encoding utf8 adds a BOM that some JSON readers reject.
[IO.File]::WriteAllText($ConfigPath, ($config | ConvertTo-Json -Depth 20), (New-Object Text.UTF8Encoding $false))
Write-Host "Connected the 'meetings' connector in $ConfigPath"

Write-Host ""
Write-Host "Using Claude Code too? Run:" -ForegroundColor Cyan
Write-Host "  claude mcp add --scope user meetings -- `"$VenvPython`" -m meeting_assistant.mcp_server"
Write-Host ""
Write-Host "Done. Quit and restart Claude Desktop to load the meetings connector." -ForegroundColor Green
