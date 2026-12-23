# Native Windows: the same as link.sh, without administrator rights. scripts\install.py does it, also here: it checks the guards of
# every profile, shows the whole list of changes, asks at a terminal the first time or if something of yours is replaced, and does it
# all or nothing. What it put is written down in ~\.config\my-herdr\installed.json. This script finds what it needs (the real Python,
# Git Bash) and says what is missing around it. What differs from link.sh:
#   - mods and skills (folders): junctions, a change in the repo shows up at once.
#   - layouts and keys.json (files): hard links. Git replaces the file on pull, which breaks the link: run this script again after
#     every pull. With the clone on another drive than %USERPROFILE% (a Dev Drive) they are copies, and it says so.
#   - themes: copies.
#   - settings.json: a copy if there is none, without the "wsl" key (that is the distro of the app in WSL mode on another PC).
#     Afterwards it belongs to the app. One that is there already stays, and the first time it says so.
#   - commands: in %USERPROFILE%\.local\bin, a 3-line sh launcher for Git Bash, with MY_HERDR_PYTHON = the real Python (not the fake
#     Microsoft Store one), and next to it a <name>.cmd that runs it with Git's bash.exe, for PowerShell (herdr's terminals) and cmd.
#   - a second Claude profile (~\.config\my-herdr\second-profile) that does not exist yet is made.
# What is installed is in scripts\modules.tsv, by module (scripts\preferences.py set module.<name> on|off): what a module turned
# off had installed goes, if it is of this checkout. Nothing is installed from a linked git worktree, which goes away (except into
# a test's temporary home).
# If there is no git, no Git Bash, no Python 3.9 or newer, or install.py stops, nothing is changed (exit 1). Close herdr if it says that a file is open.
# Safe to repeat: with nothing to change it changes nothing, and it never overwrites a folder or file of yours.
# Saved with a BOM: PowerShell 5.1 reads .ps1 files without a BOM as ANSI. Keep it PowerShell 5.1 compatible.
#
#   powershell -ExecutionPolicy Bypass -File scripts\link.ps1 [--add] [--prune] [--dry-run]
#     --add      install the new names, keep the old names
#     --prune    remove the old (pre-English, mi-herdr) names; nothing else is touched
#     no flag    both
#     --dry-run  show what would change and write nothing
# Undo with my-unlink.

$ErrorActionPreference = "Stop"

$add = $args -contains "--add"; $prune = $args -contains "--prune"; $dry = $args -contains "--dry-run"
foreach ($a in $args) {
    if ("--add", "--prune", "--dry-run" -notcontains $a) { [Console]::Error.WriteLine("link.ps1: unknown option: $a (--add, --prune, --dry-run)"); exit 2 }
}
$repo = Split-Path -Parent $PSScriptRoot
$bin = Join-Path $env:USERPROFILE ".local\bin"
$myConfig = Join-Path $(if ($env:XDG_CONFIG_HOME) { $env:XDG_CONFIG_HOME } else { Join-Path $env:USERPROFILE ".config" }) "my-herdr"
$utf8 = New-Object System.Text.UTF8Encoding $false

# The first line that a program writes, or nothing if it fails or does not end in 15 seconds. It has nothing to read.
function Read-Answer($program, $arguments) {
    $start = New-Object Diagnostics.ProcessStartInfo $program, $arguments
    $start.UseShellExecute = $false
    $start.RedirectStandardInput = $start.RedirectStandardOutput = $start.RedirectStandardError = $true
    $start.EnvironmentVariables["PYTHON_MANAGER_AUTOMATIC_INSTALL"] = "false"     # Python's install manager: to look is not to install
    try { $p = [Diagnostics.Process]::Start($start) } catch { return "" }
    $p.StandardInput.Close()
    $out = $p.StandardOutput.ReadToEndAsync(); $null = $p.StandardError.ReadToEndAsync()
    if (-not $p.WaitForExit(15000)) {
        try { & "$env:SystemRoot\System32\taskkill.exe" /T /F /PID $p.Id 2>&1 | Out-Null } catch { }
        return ""
    }
    if ($p.ExitCode -ne 0 -or -not $out.Wait(5000)) { return "" }
    return ($out.Result -split "\r?\n")[0]
}

# Real Python, 3.9 or newer (as link.sh): py -3, python or python3. In WindowsApps there are the fake ones of the Microsoft Store and
# also the py of Python's install manager, so each one is asked: the fake ones do not answer (without arguments they open the Store).
# A Python installed from the Store answers with its path, which is in WindowsApps, and does not count.
function Find-Python {
    foreach ($c in @(@("py", "-3 "), @("python", ""), @("python3", ""))) {
        $cmd = Get-Command $c[0] -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $cmd) { continue }
        # In base64: Python and PowerShell do not agree on how to write an accent, as in some user folders.
        $a = $c[1] + "-c ""import base64, sys; print(base64.b64encode(sys.executable.encode('utf-16-le')).decode() if sys.version_info >= (3, 9) else '')"""
        try { $exe = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String("$(Read-Answer $cmd.Source $a)")) } catch { continue }
        if ($exe -and (Test-Path -LiteralPath $exe) -and $exe -notlike "*\WindowsApps\*") { return $exe }
    }
    return $null
}

# Git for Windows' bash.exe (Git\bin\bash.exe), never WSL's System32\bash.exe.
function Find-GitBash {
    $c = @($env:CLAUDE_CODE_GIT_BASH_PATH)
    $git = Get-Command git.exe -ErrorAction SilentlyContinue
    if ($git) {
        $top = Split-Path (Split-Path $git.Source)      # ...\Git\cmd\git.exe; from inside Git Bash, ...\Git\mingw64\bin\git.exe (ucrt64 since Git 2.56)
        if ((Split-Path $top -Leaf) -match "^(mingw|clang|ucrt)") { $top = Split-Path $top }
        $c += Join-Path $top "bin\bash.exe"
    }
    $c += @("$env:ProgramFiles\Git\bin\bash.exe", "$env:LOCALAPPDATA\Programs\Git\bin\bash.exe")
    foreach ($p in $c) {
        if ($p -and $p -notlike "*\System32\*" -and (Test-Path -LiteralPath $p -PathType Leaf)) { return (Resolve-Path -LiteralPath $p).Path }
    }
    return $null
}

# Whether $dir is on the saved user or system PATH: what new terminals and the app get
# (a PATH changed only in this window does not count).
function Test-OnPath($dir) {
    $all = @([Environment]::GetEnvironmentVariable("Path", "User"), [Environment]::GetEnvironmentVariable("Path", "Machine")) -join ";"
    foreach ($e in $all -split ";") {
        if ($e -and [Environment]::ExpandEnvironmentVariables($e).TrimEnd('\') -ieq $dir.TrimEnd('\')) { return $true }
    }
    return $false
}

$py = Find-Python
if (-not $py) {
    Write-Warning "No Python 3.9 or newer (only the Microsoft Store launcher, an older one or nothing): the guards and the hooks need it, so nothing was changed. Install Python 3 (python.org or winget install Python.Python.3.12) and run again."
    exit 1
}
if (-not (Get-Command git.exe -ErrorAction SilentlyContinue)) {
    Write-Warning "No git on your PATH, so nothing was changed. Install Git for Windows (git-scm.com or winget install Git.Git), open a new terminal and run again."
    exit 1
}
$bash = Find-GitBash
if (-not $bash) {
    Write-Warning "Git Bash (Git for Windows' bin\bash.exe) not found, so nothing was changed: the guards, the other hooks and herdr's panels run with it. Install Git for Windows (git-scm.com or winget install Git.Git), open a new terminal and run again."
    exit 1
}

# Its output and input are left alone (not captured, not piped): it asks the person at this terminal. What it writes to stderr is not
# an error of this script: only its exit code counts. Both variables are only for it, and are put back.
$kept = $env:MY_HERDR_PYTHON, $env:CLAUDE_CODE_GIT_BASH_PATH
try {
    $ErrorActionPreference = "Continue"
    $env:MY_HERDR_PYTHON = $py; $env:CLAUDE_CODE_GIT_BASH_PATH = $bash
    & $py -I (Join-Path $repo "scripts\install.py") @args
    $code = $LASTEXITCODE
} finally {
    $env:MY_HERDR_PYTHON, $env:CLAUDE_CODE_GIT_BASH_PATH = $kept
    $ErrorActionPreference = "Stop"
}
if ($code -ne 0) { exit $code }
if ($dry -or ($prune -and -not $add)) { exit 0 }

# Tools only one profile has (user MCP servers, plugins, other skills): reported by name, never copied (as link.sh).
$ErrorActionPreference = "Continue"
& $py -I (Join-Path $repo "scripts\claude_account.py") diff
$ErrorActionPreference = "Stop"

# The app runs sh for most mods (Files, Agents, Log friction, the plan pill, the viewer): Git's bin
# folder (not usr\bin, which hides Windows programs) must be on the PATH it inherits.
$gitBin = Split-Path $bash
if (-not (Test-OnPath $gitBin)) {
    Write-Warning "$gitBin is not on your PATH: herdr's mods run sh and will fail (Files, Agents, Log friction, the plan pill). Add it to the user Path (Settings > Environment variables; not Git\usr\bin) and restart herdr."
}
if (-not (Test-OnPath $bin)) { Write-Warning "$bin is not on your PATH. Add it (Settings > Environment variables > user Path) to use fric, spawn-child, my-issue... and restart herdr and Claude Code." }

# This machine's display name (session labels "<machine> <name>", my-name): the word the other machine uses for
# this one in its hc addresses. Asked once when interactive; an existing file is never overwritten. Not with the
# machines module off: there is no other machine to agree with.
$machineNameFile = Join-Path $myConfig "machine-name"
$machinesOff = @(Get-Content -LiteralPath (Join-Path $myConfig "modules") -ErrorAction SilentlyContinue) -contains "machines=off"
if (-not (Test-Path -LiteralPath $machineNameFile) -and -not $machinesOff) {
    $mn = $null
    if ([Environment]::UserInteractive -and -not [Console]::IsInputRedirected) {
        # Read-Host throws under -NonInteractive: then it is a warning, and link.ps1 goes on.
        try { $mn = "$(Read-Host 'Short name for this computer (a-z 0-9, e.g. laptop). If you link another one, it has to call this one the same')".Trim() } catch { $mn = $null }
    }
    if ($null -eq $mn) {
        Write-Warning "No $machineNameFile`: this computer has no short name for the labels of its sessions (fric's is used). Choose one (a-z 0-9, e.g. laptop; a computer linked to this one has to call it the same): Set-Content -Encoding ascii -Path '$machineNameFile' -Value <name>"
    } elseif ($mn -cmatch '^[a-z0-9]+$') {
        New-Item -ItemType Directory -Force $myConfig | Out-Null
        [IO.File]::WriteAllText($machineNameFile, "$mn`n", $utf8); Write-Host "wrote: $machineNameFile"
    } else {
        Write-Warning "not a valid machine name (a-z 0-9); create it later: Set-Content -Encoding ascii -Path '$machineNameFile' -Value <name>"
    }
}

# Git Bash reads ~ as HOME (if set), Python as USERPROFILE: they must be the same folder, or fric,
# my-grant and the hooks read different ~/.config/my-herdr and ~/.cache/my-herdr folders.
if ($env:HOME -and ($env:HOME -replace '/', '\').TrimEnd('\') -ine $env:USERPROFILE.TrimEnd('\')) {
    Write-Warning "HOME is set to $env:HOME, not your USERPROFILE ($env:USERPROFILE): Git Bash and Python will read different ~/.config/my-herdr folders. Remove the HOME variable or set it to $env:USERPROFILE."
}
exit 0
