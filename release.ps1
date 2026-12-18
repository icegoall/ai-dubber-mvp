[CmdletBinding()]
param(
    [string]$Version = "1.0.0",
    [switch]$SkipTests,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $RepoRoot

function Write-Step {
    param([int]$Number, [string]$Title)
    Write-Host "`n=== [$Number/6] $Title ===" -ForegroundColor Cyan
}

function Assert-WithinReleaseDirectory {
    param([string]$Candidate, [string]$ReleaseDirectory)
    $rootFull = [System.IO.Path]::GetFullPath($ReleaseDirectory)
    $rootPrefix = $rootFull.TrimEnd([char[]]@(
        [System.IO.Path]::DirectorySeparatorChar,
        [System.IO.Path]::AltDirectorySeparatorChar
    )) + [System.IO.Path]::DirectorySeparatorChar
    $candidateFull = [System.IO.Path]::GetFullPath($Candidate)
    if (-not $candidateFull.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to remove a path outside the release directory: $candidateFull"
    }
}

try {
    if ($Version -notmatch '^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$') {
        throw "Invalid version '$Version'. Use a version such as 1.0.0 or 1.2.0-rc.1."
    }

    Write-Step 1 "Environment and Python resolution"
    Write-Host "Repository: $RepoRoot"
    $VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $VenvPython -PathType Leaf) {
        $Python = $VenvPython
        Write-Host "Python: $Python (project virtual environment)"
    }
    else {
        $PythonCommand = Get-Command python -ErrorAction SilentlyContinue
        if ($null -eq $PythonCommand) {
            throw "Python was not found. Install Python 3.11+ or create .venv first."
        }
        $Python = $PythonCommand.Source
        Write-Host "Python: $Python (PATH)"
    }

    Write-Step 2 "Automated test gate"
    if ($SkipTests) {
        Write-Host "Skipped by -SkipTests."
    }
    else {
        $CompileFiles = @(
            (Join-Path $RepoRoot "main.py"),
            (Join-Path $RepoRoot "gui.py"),
            (Join-Path $RepoRoot "build_windows.py"),
            (Join-Path $RepoRoot "scripts\generate_icon.py")
        )
        $CompileFiles += @(
            Get-ChildItem -Path (Join-Path $RepoRoot "src"), (Join-Path $RepoRoot "tests") `
                -Recurse -File -Filter "*.py" | ForEach-Object { $_.FullName }
        )
        Write-Host "Compiling $($CompileFiles.Count) Python files..."
        & $Python -m py_compile @CompileFiles
        if ($LASTEXITCODE -ne 0) {
            throw "py_compile failed with exit code $LASTEXITCODE."
        }

        $env:QT_QPA_PLATFORM = "offscreen"
        Write-Host "Running the complete offscreen test suite..."
        & $Python -m unittest discover -s tests -v
        if ($LASTEXITCODE -ne 0) {
            throw "The unittest suite failed with exit code $LASTEXITCODE."
        }
    }

    Write-Step 3 "Icon and PyInstaller onedir build"
    $IconPath = Join-Path $RepoRoot "assets\icon.ico"
    if (-not (Test-Path -LiteralPath $IconPath -PathType Leaf)) {
        Write-Host "Icon missing; generating application icons..."
        & $Python scripts/generate_icon.py
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $IconPath -PathType Leaf)) {
            throw "Icon generation failed or assets\icon.ico was not created."
        }
    }
    else {
        Write-Host "Icon found: $IconPath"
    }

    if ($DryRun) {
        $ReleaseScriptText = Get-Content -LiteralPath $PSCommandPath -Raw
        foreach ($Marker in @("Compress-Archive", "Get-FileHash", "/DMyAppVersion=", "installer.iss")) {
            if (-not $ReleaseScriptText.Contains($Marker)) {
                throw "Dry-run stage validation failed: release.ps1 is missing '$Marker'."
            }
        }
        & $Python build_windows.py --dry-run --skip-ffmpeg
        if ($LASTEXITCODE -ne 0) {
            throw "The PyInstaller dry run failed with exit code $LASTEXITCODE."
        }
        $SpecPath = Join-Path $RepoRoot "AIDubberStudio.spec"
        if (-not (Test-Path -LiteralPath $SpecPath -PathType Leaf)) {
            throw "The dry run did not create AIDubberStudio.spec."
        }
        $SpecText = Get-Content -LiteralPath $SpecPath -Raw
        foreach ($Marker in @("collect_all", "faster_whisper", "ctranslate2", "edge_tts", "icon='assets/icon.ico'")) {
            if (-not $SpecText.Contains($Marker)) {
                throw "The generated spec is missing required runtime configuration: $Marker"
            }
        }
        Write-Host "Dry run passed: test/build/archive/installer/checksum stages are present; no release binaries were built."
        exit 0
    }

    $PyInstallerOutput = $null
    $PyInstallerExitCode = 1
    try {
        $PyInstallerOutput = & $Python -m PyInstaller --version 2>&1
        $PyInstallerExitCode = $LASTEXITCODE
    }
    catch {
        $PyInstallerOutput = $_.Exception.Message
        $PyInstallerExitCode = 1
    }
    if ($PyInstallerExitCode -ne 0) {
        Write-Host "PyInstaller is not available in the selected Python environment." -ForegroundColor Yellow
        Write-Host "Install it with: python -m pip install -r requirements-build.txt" -ForegroundColor Yellow
        if ($PyInstallerOutput) {
            Write-Host $PyInstallerOutput
        }
        exit 1
    }
    Write-Host "PyInstaller $PyInstallerOutput"
    & $Python build_windows.py --clean
    if ($LASTEXITCODE -ne 0) {
        throw "The PyInstaller release build failed with exit code $LASTEXITCODE."
    }

    $DistDirectory = Join-Path $RepoRoot "dist\AIDubberStudio"
    $AppExecutable = Join-Path $DistDirectory "AIDubberStudio.exe"
    if (-not (Test-Path -LiteralPath $AppExecutable -PathType Leaf)) {
        throw "The build completed but the application executable is missing: $AppExecutable"
    }

    Write-Host "Removing local working data from the frozen distribution, if present..."
    $WorkingDirectories = @("temp", "output", "input")
    $FoundWorkingDirectories = @(
        Get-ChildItem -LiteralPath $DistDirectory -Directory -Recurse -Force |
            Where-Object { $_.Name -in $WorkingDirectories } |
            Sort-Object -Property @{ Expression = { $_.FullName.Length }; Descending = $true }
    )
    foreach ($Directory in $FoundWorkingDirectories) {
        if (Test-Path -LiteralPath $Directory.FullName) {
            Assert-WithinReleaseDirectory -Candidate $Directory.FullName -ReleaseDirectory $DistDirectory
            Remove-Item -LiteralPath $Directory.FullName -Recurse -Force
        }
    }
    $SettingsFiles = @(
        Get-ChildItem -LiteralPath $DistDirectory -File -Filter "settings.json" -Recurse -Force |
            Where-Object { $_.Directory.Name -eq "config" }
    )
    foreach ($SettingsFile in $SettingsFiles) {
        Assert-WithinReleaseDirectory -Candidate $SettingsFile.FullName -ReleaseDirectory $DistDirectory
        Remove-Item -LiteralPath $SettingsFile.FullName -Force
    }

    foreach ($ToolName in @("ffmpeg.exe", "ffprobe.exe")) {
        $BundledTool = Join-Path $DistDirectory "bin\$ToolName"
        if (Test-Path -LiteralPath $BundledTool -PathType Leaf) {
            Write-Host "Bundled tool: $BundledTool"
        }
        else {
            Write-Host "WARNING: $ToolName was not staged; configure it in Settings or add it to PATH." -ForegroundColor Yellow
        }
    }

    Write-Step 4 "Portable ZIP archive"
    $InstallerOutput = Join-Path $RepoRoot "installer_out"
    New-Item -ItemType Directory -Path $InstallerOutput -Force | Out-Null
    $PortableArchive = Join-Path $InstallerOutput "AIDubberStudio_v${Version}_Windows_Portable.zip"
    $ArchiveCreated = $false
    for ($Attempt = 1; $Attempt -le 4; $Attempt++) {
        try {
            Compress-Archive -Path $DistDirectory -DestinationPath $PortableArchive -Force
            $ArchiveCreated = Test-Path -LiteralPath $PortableArchive -PathType Leaf
            if ($ArchiveCreated) { break }
        }
        catch {
            if ($Attempt -ge 4) { throw }
            Write-Host "ZIP attempt $Attempt encountered a file lock or transient I/O error; retrying in 3 seconds." -ForegroundColor Yellow
            Start-Sleep -Seconds 3
        }
    }
    if (-not $ArchiveCreated) {
        throw "Portable ZIP was not created: $PortableArchive"
    }
    Write-Host "Portable ZIP: $PortableArchive"

    Write-Step 5 "Inno Setup 6 installer compilation"
    $IsccCandidates = @()
    if ($env:LOCALAPPDATA) {
        $IsccCandidates += Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
    }
    $ProgramFilesX86 = [System.Environment]::GetEnvironmentVariable("ProgramFiles(x86)")
    $ProgramFiles = [System.Environment]::GetEnvironmentVariable("ProgramFiles")
    if ($ProgramFilesX86) {
        $IsccCandidates += Join-Path $ProgramFilesX86 "Inno Setup 6\ISCC.exe"
    }
    if ($ProgramFiles) {
        $IsccCandidates += Join-Path $ProgramFiles "Inno Setup 6\ISCC.exe"
    }
    $IsccCommand = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($IsccCommand) {
        $IsccCandidates += $IsccCommand.Source
    }
    $IsccPath = $IsccCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if ($IsccPath) {
        Write-Host "Inno Setup compiler: $IsccPath"
        & $IsccPath "/DMyAppVersion=$Version" (Join-Path $RepoRoot "installer.iss")
        if ($LASTEXITCODE -ne 0) {
            throw "Inno Setup compilation failed with exit code $LASTEXITCODE."
        }
        $SetupExecutable = Join-Path $InstallerOutput "Setup_AIDubberStudio_v${Version}.exe"
        if (-not (Test-Path -LiteralPath $SetupExecutable -PathType Leaf)) {
            throw "Inno Setup returned success but the setup executable is missing: $SetupExecutable"
        }
        Write-Host "Setup installer: $SetupExecutable"
    }
    else {
        Write-Host "WARNING: Inno Setup 6 not found — install via: winget install -e --id JRSoftware.InnoSetup" -ForegroundColor Yellow
        Write-Host "The portable ZIP is still available."
    }

    Write-Step 6 "Release artifacts and SHA-256 checksums"
    $ArtifactFiles = @()
    if (Test-Path -LiteralPath $DistDirectory) {
        $ArtifactFiles += @(Get-ChildItem -LiteralPath $DistDirectory -File -Recurse -Force)
    }
    if (Test-Path -LiteralPath $InstallerOutput) {
        $ArtifactFiles += @(Get-ChildItem -LiteralPath $InstallerOutput -File -Recurse -Force)
    }
    $ArtifactSummary = foreach ($Artifact in $ArtifactFiles) {
        $RelativePath = $Artifact.FullName.Substring($RepoRoot.Length).TrimStart([char[]]@("\", "/"))
        $Hash = Get-FileHash -LiteralPath $Artifact.FullName -Algorithm SHA256
        [PSCustomObject]@{
            Path = $RelativePath
            SizeMB = [Math]::Round($Artifact.Length / 1MB, 2)
            SHA256 = $Hash.Hash
        }
    }
    if ($ArtifactSummary) {
        $ArtifactSummary | Format-Table -AutoSize
    }
    else {
        Write-Host "No release files were found to summarize." -ForegroundColor Yellow
    }
    Write-Host "Release automation completed for version $Version." -ForegroundColor Green
}
catch {
    Write-Host "RELEASE FAILED: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
