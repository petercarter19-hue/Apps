# Removes Chirpy from the folder this file is in: stops it, removes its Start menu entry and its
# start-at-sign-in entry, then removes only Chirpy's owned files and folders (your words, fixes and history
# in it too) after you say yes, leaving any unrelated, added, or edited files untouched.
param([switch]$Yes)
$ErrorActionPreference = 'Stop'

$dir = [IO.Path]::GetFullPath($PSScriptRoot).TrimEnd('\')
$markerName = '.voicetool-light-from-daily'
$markerPath = Join-Path $dir $markerName
$manifestName = '.chirpy-owned.tsv'
$manifestPath = Join-Path $dir $manifestName

function Test-NotReparsePoint([IO.FileSystemInfo]$item) {
    return ($null -ne $item) -and (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -eq 0)
}

function Test-IsChildPath([string]$baseDir, [string]$candidatePath) {
    $root = [IO.Path]::GetFullPath($baseDir).TrimEnd('\') + '\'
    $full = [IO.Path]::GetFullPath($candidatePath)
    return $full.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)
}

function Test-IsGeneratedTemp([string]$name, [string]$prefix) {
    if ($name.Length -lt ($prefix.Length + 14)) { return $false }
    if (-not $name.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { return $false }
    if (-not $name.EndsWith('.tmp', [StringComparison]::OrdinalIgnoreCase)) { return $false }
    $rest = $name.Substring($prefix.Length, $name.Length - $prefix.Length - 4)
    return $rest -cmatch '^\d{1,10}-[0-9a-f]{8}$'
}

function Test-IsGeneratedCopy([string]$name, [string]$prefix, [string]$ext) {
    if ($name.Length -lt ($prefix.Length + $ext.Length + 15)) { return $false }
    if (-not $name.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { return $false }
    if (-not $name.EndsWith($ext, [StringComparison]::OrdinalIgnoreCase)) { return $false }
    $rest = $name.Substring($prefix.Length, $name.Length - $prefix.Length - $ext.Length)
    if ($rest -notmatch '^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})(?:-([2-9]|[1-9]\d))?$') { return $false }
    $year = [int]$Matches[1]; $month = [int]$Matches[2]; $day = [int]$Matches[3]
    $hour = [int]$Matches[4]; $minute = [int]$Matches[5]; $second = [int]$Matches[6]
    if ($year -lt 1 -or $month -lt 1 -or $month -gt 12 -or $hour -gt 23 -or $minute -gt 59 -or $second -gt 59) { return $false }
    return ($day -ge 1 -and $day -le [DateTime]::DaysInMonth($year, $month))
}

function Test-IsOwnedSoundFile([string]$name) {
    return $name -match '^\d+-\d+(?:_\d+-\d+)*_v\d+\.wav$'
}

function Get-FileSha256Hex([string]$path) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $fs = [IO.File]::Open($path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
        try {
            $bytes = $sha.ComputeHash($fs)
            return ([BitConverter]::ToString($bytes) -replace '-', '').ToLowerInvariant()
        } finally {
            $fs.Dispose()
        }
    } finally {
        $sha.Dispose()
    }
}

if (-not (Test-Path -LiteralPath $dir -PathType Container)) { Write-Host 'This is not a Chirpy folder. Nothing was removed.'; exit 1 }
$dirInfo = Get-Item -LiteralPath $dir -Force
if (-not (Test-NotReparsePoint $dirInfo)) { Write-Host 'This folder is a redirect and cannot be removed safely. Nothing was removed.'; exit 1 }
if (-not (Test-Path -LiteralPath $markerPath -PathType Leaf)) { Write-Host 'This is not a Chirpy folder. Nothing was removed.'; exit 1 }
$markerInfo = Get-Item -LiteralPath $markerPath -Force
if (-not (Test-NotReparsePoint $markerInfo)) { Write-Host 'This is not a Chirpy folder. Nothing was removed.'; exit 1 }

$answer = if ($Yes) { 'Y' } else { Read-Host "Remove Chirpy from $dir, with its words, fixes and history? Type Y to remove" }
if ($answer -ne 'Y' -and $answer -ne 'y') { Write-Host 'Nothing was removed.'; exit 0 }

$failed = New-Object System.Collections.Generic.List[string]
function Add-Failure([string]$item) {
    if (-not $failed.Contains($item)) { [void]$failed.Add($item) }
}

$ownedManifest = @{}
$ownedPycKeys = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
$hasManifest = $false
if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
    try {
        $mInfo = Get-Item -LiteralPath $manifestPath -Force
        if (Test-NotReparsePoint $mInfo) {
            $manifestValid = $true
            foreach ($line in @(Get-Content -LiteralPath $manifestPath -Encoding UTF8)) {
                if ([string]::IsNullOrWhiteSpace($line)) { continue }
                if ($line -match '^([^\t]+)\t([0-9a-f]{64})$') {
                    $relNorm = $Matches[1].Replace('/', '\')
                    if ([IO.Path]::IsPathRooted($relNorm) -or ($relNorm.Split('\') -contains '..')) {
                        $manifestValid = $false
                        break
                    }
                    $ownedManifest[$relNorm] = $Matches[2]
                    if ($relNorm.EndsWith('.py', [StringComparison]::OrdinalIgnoreCase)) {
                        $parentDir = [IO.Path]::GetDirectoryName($relNorm)
                        $stem = [IO.Path]::GetFileNameWithoutExtension($relNorm)
                        $pycPrefix = if ($parentDir) { "$parentDir\__pycache__\$stem" } else { "__pycache__\$stem" }
                        [void]$ownedPycKeys.Add($pycPrefix)
                    }
                } else {
                    $manifestValid = $false
                    break
                }
            }
            if ($manifestValid -and ($ownedManifest.Count -gt 0)) {
                $hasManifest = $true
            } else {
                $ownedManifest.Clear()
                $ownedPycKeys.Clear()
            }
        }
    } catch {
        $ownedManifest.Clear()
        $ownedPycKeys.Clear()
        Add-Failure $manifestName
    }
}

$ownedRuntimeRootFiles = @(
    'python.exe', 'pythonw.exe', 'python3.dll', 'python313.dll', 'python313._pth',
    'vcruntime140.dll', 'vcruntime140_1.dll', 'msvcp140.dll', 'msvcp140_1.dll',
    'msvcp140_2.dll', 'concrt140.dll', 'LICENSE.txt'
)
$ownedSitePackageSingleFiles = @(
    'sitecustomize.py', 'bottle.py', 'six.py', 'sounddevice.py', 'typing_extensions.py', 'pywin32.pth'
)
$ownedSitePackageSingleFileModules = @(
    'sitecustomize', 'bottle', 'six', 'sounddevice', 'typing_extensions'
)
$ownedSitePackageTop = @(
    'sitecustomize.py', 'bottle.py', 'six.py', 'sounddevice.py', 'typing_extensions.py',
    'pywin32.pth', 'certifi', 'cffi', 'clr_loader', 'flatbuffers', 'numpy', 'numpy.libs',
    'onnx_asr', 'onnxruntime', 'packaging', 'PIL', 'google', 'proxy_tools', 'psutil',
    'pycparser', 'pynput', 'pystray', 'pythonnet', 'webview', 'win32', 'win32com',
    'win32comext', 'pywin32_system32', '_sounddevice_data', 'truststore', '__pycache__'
)
$ownedSitePackageDistPrefixes = @(
    'bottle-', 'certifi-', 'cffi-', 'clr_loader-', 'flatbuffers-', 'numpy-', 'onnx_asr-',
    'onnxruntime-', 'packaging-', 'pillow-', 'protobuf-', 'proxy_tools-', 'psutil-',
    'pycparser-', 'pynput-', 'pystray-', 'pythonnet-', 'pywebview-', 'pywin32-', 'six-',
    'sounddevice-', 'truststore-', 'typing_extensions-'
)
$ownedAppModules = @(
    'app_window_win', 'commands', 'corrections', 'light_files', 'light_keys', 'light_start',
    'mic_light', 'screen_layout', 'settings_window', 'spelling', 'ui_api', 'usual_words', 'voicetool'
)

function Test-IsOwnedPycacheFile([string]$relDir, [string]$fileName) {
    if ($fileName -notmatch '^([A-Za-z0-9_.-]+)\.cpython-313(?:\.opt-[12])?\.pyc$') { return $false }
    $mod = $Matches[1]
    if ($hasManifest) {
        $prefix = if ($relDir) { "$relDir\$mod" } else { $mod }
        return $ownedPycKeys.Contains($prefix) -or ($relDir -ieq '__pycache__' -and ($ownedAppModules -contains $mod))
    }
    if ($relDir -ieq '__pycache__') { return $ownedAppModules -contains $mod }
    if ($relDir -ieq 'python\Lib\site-packages\__pycache__') {
        return ($ownedSitePackageSingleFileModules -contains $mod) -or ($mod -match '^pythoncom\d*$')
    }
    return $false
}

function Test-IsOwnedRuntimeRel([string]$relPath, [bool]$isSitePkgRoot = $false) {
    if ($hasManifest) {
        if ($ownedManifest.ContainsKey($relPath)) { return $true }
        $dirPart = [IO.Path]::GetDirectoryName($relPath)
        $fileName = [IO.Path]::GetFileName($relPath)
        if ($dirPart -and $dirPart.EndsWith('\__pycache__', [StringComparison]::OrdinalIgnoreCase)) {
            return Test-IsOwnedPycacheFile $dirPart $fileName
        }
        return $false
    }
    $parts = $relPath.Split('\')
    if ($parts.Length -eq 2 -and $parts[0] -ieq 'python') {
        return $ownedRuntimeRootFiles -contains $parts[1]
    }
    if ($parts.Length -eq 4 -and $parts[0] -ieq 'python' -and $parts[1] -ieq 'Lib' -and $parts[2] -ieq 'site-packages') {
        $top = $parts[3]
        return ($ownedSitePackageSingleFiles -contains $top) -or ($top -match '^(_cffi_backend[^\\]*\.pyd|pythoncom\d*\.py)$')
    }
    if ($parts.Length -eq 5 -and $parts[0] -ieq 'python' -and $parts[1] -ieq 'Lib' -and $parts[2] -ieq 'site-packages' -and $parts[3] -ieq '__pycache__') {
        return Test-IsOwnedPycacheFile 'python\Lib\site-packages\__pycache__' $parts[4]
    }
    return $false
}

function Remove-OwnedFile([string]$baseDir, [string]$filePath, [string]$label, [switch]$VerifyManifestHash) {
    if (-not (Test-Path -LiteralPath $filePath)) { return }
    try {
        if (-not (Test-IsChildPath $baseDir $filePath)) { Add-Failure $label; return }
        $info = Get-Item -LiteralPath $filePath -Force
        if (($info -isnot [IO.FileInfo]) -or (-not (Test-NotReparsePoint $info))) { Add-Failure $label; return }
        if ($VerifyManifestHash -and $hasManifest) {
            if ($ownedManifest.ContainsKey($label)) {
                $actual = Get-FileSha256Hex $info.FullName
                if ($actual -ine $ownedManifest[$label]) { return }
            } elseif (-not $label.EndsWith('.pyc', [StringComparison]::OrdinalIgnoreCase)) {
                return
            }
        }
        if ($info.IsReadOnly) { $info.IsReadOnly = $false }
        [IO.File]::Delete($info.FullName)
    } catch { }
    if (Test-Path -LiteralPath $filePath) { Add-Failure $label }
}

function Test-CanRemoveOwnedFile([string]$baseDir, [string]$filePath, [string]$label) {
    if (-not (Test-Path -LiteralPath $filePath)) { return $true }
    try {
        if (-not (Test-IsChildPath $baseDir $filePath)) { Add-Failure $label; return $false }
        $info = Get-Item -LiteralPath $filePath -Force
        if (($info -isnot [IO.FileInfo]) -or (-not (Test-NotReparsePoint $info))) { Add-Failure $label; return $false }
        if ($info.IsReadOnly) { $info.IsReadOnly = $false }
        $fs = [IO.File]::Open($info.FullName, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
        $fs.Dispose()
        return $true
    } catch {
        Add-Failure $label
        return $false
    }
}

function Remove-EmptyDirIfOwned([string]$baseDir, [string]$targetDir) {
    if (-not (Test-Path -LiteralPath $targetDir)) { return }
    try {
        if ($targetDir.TrimEnd('\') -ine $baseDir.TrimEnd('\') -and (-not (Test-IsChildPath $baseDir $targetDir))) { return }
        $info = Get-Item -LiteralPath $targetDir -Force
        if (($info -isnot [IO.DirectoryInfo]) -or (-not (Test-NotReparsePoint $info))) { return }
        if ((Get-ChildItem -LiteralPath $info.FullName -Force | Select-Object -First 1)) { return }
        [IO.Directory]::Delete($info.FullName, $false)
    } catch { }
}

function Remove-OwnedSubdirFiles([string]$baseDir, [string]$subDir, [string[]]$allowedNames, [string]$allowedPattern = '') {
    if (-not (Test-Path -LiteralPath $subDir)) { return }
    if (-not (Test-IsChildPath $baseDir $subDir)) { Add-Failure (Split-Path -Leaf $subDir); return }
    try {
        $info = Get-Item -LiteralPath $subDir -Force
        if (($info -isnot [IO.DirectoryInfo]) -or (-not (Test-NotReparsePoint $info))) {
            Add-Failure (Split-Path -Leaf $subDir)
            return
        }
        $entries = @(Get-ChildItem -LiteralPath $info.FullName -Force)
    } catch {
        Add-Failure (Split-Path -Leaf $subDir)
        return
    }
    $relDir = $info.FullName.Substring($baseDir.Length + 1)
    foreach ($entry in $entries) {
        if ($entry -is [IO.DirectoryInfo]) { continue }
        $rel = $entry.FullName.Substring($baseDir.Length + 1)
        if ($relDir -ieq '__pycache__') {
            $allowed = Test-IsOwnedPycacheFile $relDir $entry.Name
        } elseif ($hasManifest) {
            $allowed = $ownedManifest.ContainsKey($rel)
        } else {
            $matchName = ($allowedNames -contains $entry.Name)
            $matchPattern = ($allowedPattern -and ($entry.Name -match $allowedPattern))
            $allowed = $matchName -or $matchPattern
        }
        if ($allowed) {
            Remove-OwnedFile $baseDir $entry.FullName $rel -VerifyManifestHash
        }
    }
    Remove-EmptyDirIfOwned $baseDir $info.FullName
}

function Remove-OwnedRuntimeTree([string]$baseDir, [string]$runtimeDir) {
    if (-not (Test-Path -LiteralPath $runtimeDir)) { return }
    if (-not (Test-IsChildPath $baseDir $runtimeDir)) { Add-Failure 'python'; return }
    try {
        $rootInfo = Get-Item -LiteralPath $runtimeDir -Force
        if (($rootInfo -isnot [IO.DirectoryInfo]) -or (-not (Test-NotReparsePoint $rootInfo))) {
            Add-Failure 'python'
            return
        }
    } catch {
        Add-Failure 'python'
        return
    }
    $dirsToPrune = New-Object System.Collections.Generic.List[string]
    $stack = New-Object System.Collections.Generic.Stack[IO.DirectoryInfo]
    $stack.Push($rootInfo)
    while ($stack.Count -gt 0) {
        $cur = $stack.Pop()
        [void]$dirsToPrune.Add($cur.FullName)
        try {
            $entries = @(Get-ChildItem -LiteralPath $cur.FullName -Force)
        } catch {
            Add-Failure ($cur.FullName.Substring($baseDir.Length + 1))
            continue
        }
        foreach ($entry in $entries) {
            $rel = $entry.FullName.Substring($baseDir.Length + 1)
            if (-not (Test-NotReparsePoint $entry)) {
                Add-Failure $rel
                continue
            }
            if ($entry -is [IO.DirectoryInfo]) {
                $curRel = $cur.FullName.Substring($baseDir.Length + 1)
                if ($hasManifest) {
                    $prefix = $rel + '\'
                    $allowedDir = $false
                    foreach ($k in $ownedManifest.Keys) {
                        if ($k.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { $allowedDir = $true; break }
                    }
                    if (-not $allowedDir -and ($entry.Name -ieq '__pycache__')) {
                        foreach ($pk in $ownedPycKeys) {
                            if ($pk.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { $allowedDir = $true; break }
                        }
                    }
                    if (-not $allowedDir) { continue }
                } else {
                    if ($curRel -ieq 'python' -and ($entry.Name -ine 'Lib')) { continue }
                    elseif ($curRel -ieq 'python\Lib' -and ($entry.Name -ine 'site-packages')) { continue }
                    elseif ($curRel -ieq 'python\Lib\site-packages' -and ($entry.Name -ine '__pycache__')) { continue }
                    elseif ($curRel -ine 'python' -and $curRel -ine 'python\Lib' -and $curRel -ine 'python\Lib\site-packages') { continue }
                }
                $stack.Push($entry)
            } elseif (Test-IsOwnedRuntimeRel $rel) {
                Remove-OwnedFile $baseDir $entry.FullName $rel -VerifyManifestHash
            }
        }
    }
    for ($i = $dirsToPrune.Count - 1; $i -ge 0; $i--) {
        Remove-EmptyDirIfOwned $baseDir $dirsToPrune[$i]
    }
}

function Get-OwnedChirpyProcesses([string]$baseDir) {
    $norm = [IO.Path]::GetFullPath($baseDir).TrimEnd('\')
    function Test-IsChirpyCmd([string]$cmd, [string]$installNorm) {
        $tokens = New-Object System.Collections.Generic.List[string]
        $sb = New-Object System.Text.StringBuilder
        $inQ = $false
        $hasTok = $false
        $i = 0
        $n = $cmd.Length
        while ($i -lt $n) {
            $c = $cmd[$i]
            if ($c -eq [char]92) {
                $bs = 0
                while ($i -lt $n -and $cmd[$i] -eq [char]92) { $bs++; $i++ }
                if ($i -lt $n -and $cmd[$i] -eq [char]34) {
                    $pairs = [int]($bs / 2)
                    if ($pairs -gt 0) { [void]$sb.Append(([string][char]92) * $pairs) }
                    if (($bs % 2) -eq 1) { [void]$sb.Append([char]34) } else { $inQ = -not $inQ }
                    $hasTok = $true
                    $i++
                } else {
                    [void]$sb.Append(([string][char]92) * $bs)
                    $hasTok = $true
                }
            } elseif ($c -eq [char]34) {
                $inQ = -not $inQ
                $hasTok = $true
                $i++
            } elseif ((-not $inQ) -and [char]::IsWhiteSpace($c)) {
                if ($hasTok) { [void]$tokens.Add($sb.ToString()); [void]$sb.Clear(); $hasTok = $false }
                $i++
            } else {
                [void]$sb.Append($c)
                $hasTok = $true
                $i++
            }
        }
        if ($hasTok) { [void]$tokens.Add($sb.ToString()) }
        if ($tokens.Count -lt 2) { return $false }
        $scriptArg = $null
        $k = 1
        while ($k -lt $tokens.Count) {
            $a = $tokens[$k]
            if ($a -eq '--') {
                if (($k + 1) -lt $tokens.Count) { $scriptArg = $tokens[$k + 1] }
                break
            }
            if (($a -cmatch '^-[cm]') -or ($a -eq '-') -or ($a -eq '-h') -or ($a -eq '--help') -or ($a -eq '-V') -or ($a -eq '--version')) {
                return $false
            }
            if (($a -ceq '-W') -or ($a -ceq '-X') -or ($a -eq '--check-hash-based-pycs')) {
                $k += 2
                continue
            }
            if ($a.StartsWith('-')) { $k++; continue }
            $scriptArg = $a
            break
        }
        if (-not $scriptArg) { return $false }
        if (($scriptArg -notmatch '^[A-Za-z]:[\\/]') -and (-not $scriptArg.StartsWith(([string][char]92) + [char]92))) { return $false }
        try {
            $cand = [IO.Path]::GetFullPath($scriptArg)
            return (($cand -ieq ($installNorm + '\voicetool.py')) -or ($cand -ieq ($installNorm + '\light_start.py')))
        } catch { return $false }
    }
    return @(Get-CimInstance Win32_Process | Where-Object {
        if (-not ($_.Name -in 'python.exe', 'pythonw.exe') -or -not $_.ExecutablePath -or -not $_.CommandLine) { return $false }
        try { $exeNorm = [IO.Path]::GetFullPath($_.ExecutablePath) } catch { return $false }
        return (($exeNorm -ieq ($norm + '\python\python.exe') -or $exeNorm -ieq ($norm + '\python\pythonw.exe')) -and (Test-IsChirpyCmd ([string]$_.CommandLine) $norm))
    })
}

try {
    $matched = @(Get-OwnedChirpyProcesses $dir)
    if ($matched.Count) {
        $evSignaled = $false
        try {
            $sha = [Security.Cryptography.SHA256]::Create()
            try { $hex = ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($dir.ToLowerInvariant()))) -replace '-', '').ToLowerInvariant().Substring(0, 16) } finally { $sha.Dispose() }
            $ev = $null
            if ([Threading.EventWaitHandle]::TryOpenExisting(('Local\Chirpy-Stop-' + $hex), [ref]$ev)) {
                try { if ($ev.Set()) { $evSignaled = $true } } finally { $ev.Dispose() }
            }
        } catch { }
        $closedSent = $false
        if (-not $evSignaled) {
            foreach ($p in $matched) {
                try {
                    $po = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue
                    if ($po -and $po.MainWindowHandle -ne [IntPtr]::Zero) { [void]$po.CloseMainWindow() }
                } catch { }
            }
            $closedSent = $true
        }
        $exitedCleanly = $false
        for ($i = 0; $i -lt 80; $i++) {
            $cur = @(Get-OwnedChirpyProcesses $dir)
            $alive = @($matched | Where-Object { $m = $_; $cur | Where-Object { $_.ProcessId -eq $m.ProcessId -and [string]$_.CreationDate -eq [string]$m.CreationDate } })
            if (-not $alive.Count) { $exitedCleanly = $true; break }
            if ((-not $closedSent) -and ($i -ge 10)) {
                foreach ($p in $alive) {
                    try {
                        $po = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue
                        if ($po -and $po.MainWindowHandle -ne [IntPtr]::Zero) { [void]$po.CloseMainWindow() }
                    } catch { }
                }
                $closedSent = $true
            }
            Start-Sleep -Milliseconds 150
        }
        $forced = $false
        if (-not $exitedCleanly) {
            foreach ($m in $matched) {
                $c = @(Get-OwnedChirpyProcesses $dir) | Where-Object {
                    $_.ProcessId -eq $m.ProcessId -and [string]$_.CreationDate -eq [string]$m.CreationDate -and
                    $_.ExecutablePath -ieq $m.ExecutablePath -and [string]$_.CommandLine -eq [string]$m.CommandLine
                } | Select-Object -First 1
                if ($c) {
                    $forced = $true
                    Stop-Process -Id $c.ProcessId -Force -ErrorAction SilentlyContinue
                }
            }
            Start-Sleep -Milliseconds 300
        }
        $rem = @(Get-OwnedChirpyProcesses $dir)
        $stuck = @($matched | Where-Object { $m = $_; $rem | Where-Object { $_.ProcessId -eq $m.ProcessId -and [string]$_.CreationDate -eq [string]$m.CreationDate } })
        if ($forced -and (-not $stuck.Count)) { Write-Host 'Chirpy did not exit cleanly before forced stop.' }
        if ($stuck.Count) { Add-Failure 'running Chirpy process' }
    }
} catch {
    Add-Failure 'running Chirpy process'
}

$link = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Chirpy.lnk'
if (Test-Path -LiteralPath $link) {
    try {
        $linkInfo = Get-Item -LiteralPath $link -Force
        if (-not (Test-NotReparsePoint $linkInfo)) {
            Add-Failure 'Start menu shortcut (Chirpy.lnk)'
        } else {
            $workDir = ''
            $targetPath = ''
            try {
                $sc = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
                $workDir = [string]$sc.WorkingDirectory
                $targetPath = [string]$sc.TargetPath
            } catch { }
            $sameWorkDir = $workDir -and ($workDir.TrimEnd('\') -ieq $dir)
            $sameTarget = $targetPath -and $targetPath.StartsWith($dir + '\', [StringComparison]::OrdinalIgnoreCase)
            if ($sameWorkDir -or $sameTarget) {
                [IO.File]::Delete($linkInfo.FullName)
                if (Test-Path -LiteralPath $link) { Add-Failure 'Start menu shortcut (Chirpy.lnk)' }
            }
        }
    } catch {
        Add-Failure 'Start menu shortcut (Chirpy.lnk)'
    }
}

$run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$value = (Get-ItemProperty -Path $run -Name 'Chirpy' -ErrorAction SilentlyContinue).'Chirpy'
if ($value -and $value.IndexOf($dir + '\', [StringComparison]::OrdinalIgnoreCase) -ge 0) {
    try {
        Remove-ItemProperty -Path $run -Name 'Chirpy'
    } catch {
        Add-Failure 'sign-in entry (Chirpy)'
    }
}

if ($env:TEMP -and (Test-Path -LiteralPath $env:TEMP -PathType Container)) {
    try { Set-Location -LiteralPath $env:TEMP } catch { }
    $sounds = Join-Path $env:TEMP 'voicetool-light-sounds'
    if (Test-Path -LiteralPath $sounds) {
        try {
            $soundsInfo = Get-Item -LiteralPath $sounds -Force
            if (($soundsInfo -is [IO.DirectoryInfo]) -and (Test-NotReparsePoint $soundsInfo) -and (Test-IsChildPath $env:TEMP $soundsInfo.FullName)) {
                foreach ($entry in @(Get-ChildItem -LiteralPath $soundsInfo.FullName -Force)) {
                    if ($entry -is [IO.DirectoryInfo]) { continue }
                    if (Test-IsOwnedSoundFile $entry.Name) {
                        Remove-OwnedFile $soundsInfo.FullName $entry.FullName ('temp-sound\' + $entry.Name)
                    }
                }
                Remove-EmptyDirIfOwned $env:TEMP $soundsInfo.FullName
            } elseif (-not (Test-NotReparsePoint $soundsInfo)) {
                Add-Failure 'voicetool-light-sounds'
            }
        } catch {
            Add-Failure 'voicetool-light-sounds'
        }
    }
}

$ownedRootProgramFiles = @(
    'app_window_win.py', 'commands.py', 'corrections.py', 'light_files.py', 'light_keys.py',
    'light_start.py', 'mic_light.py', 'screen_layout.py', 'settings_window.py', 'spelling.py',
    'Start Chirpy.cmd', 'Stop Chirpy.cmd', 'ui_api.py', 'usual_words.py', 'voicetool.ico', 'voicetool.py',
    'LICENSE.txt', 'THIRD-PARTY-NOTICES.md', 'README.txt'
)
foreach ($name in $ownedRootProgramFiles) {
    Remove-OwnedFile $dir (Join-Path $dir $name) $name -VerifyManifestHash
}

$ownedRootDataAndLogFiles = @(
    'config.json', 'voicetool.log', 'voicetool.log.1', 'voicetool.log.2',
    'words.txt', 'corrections.json', 'corrections_pending.json', 'history.jsonl', 'usual_words.json', 'config.json.lock'
)
foreach ($name in $ownedRootDataAndLogFiles) {
    Remove-OwnedFile $dir (Join-Path $dir $name) $name
}

try {
    foreach ($entry in @(Get-ChildItem -LiteralPath $dir -Force)) {
        if ($entry -is [IO.DirectoryInfo]) { continue }
        $n = $entry.Name
        $isGen = (Test-IsGeneratedTemp $n 'words.txt.') -or
                 (Test-IsGeneratedTemp $n 'corrections.json.') -or
                 (Test-IsGeneratedTemp $n 'usual_words.json.') -or
                 (Test-IsGeneratedTemp $n 'config.json.') -or
                 (Test-IsGeneratedCopy $n 'words.damaged-' '.txt') -or
                 (Test-IsGeneratedCopy $n 'corrections.damaged-' '.json') -or
                 (Test-IsGeneratedCopy $n 'config.damaged-' '.json') -or
                 (Test-IsGeneratedCopy $n 'config.reset-' '.json')
        if ($isGen) {
            Remove-OwnedFile $dir $entry.FullName $n
        }
    }
} catch {
    Add-Failure $dir
}

Remove-OwnedSubdirFiles $dir (Join-Path $dir 'ui') @('index.html', 'pc_overrides.js')
Remove-OwnedSubdirFiles $dir (Join-Path $dir '__pycache__') @()

$modelsRoot = Join-Path $dir 'models'
if (Test-Path -LiteralPath $modelsRoot) {
    try {
        $modelsInfo = Get-Item -LiteralPath $modelsRoot -Force
        if (($modelsInfo -is [IO.DirectoryInfo]) -and (Test-NotReparsePoint $modelsInfo) -and (Test-IsChildPath $dir $modelsInfo.FullName)) {
            $modelSub = Join-Path $modelsInfo.FullName 'parakeet-tdt-0.6b-v2'
            Remove-OwnedSubdirFiles $dir $modelSub @('config.json', 'vocab.txt', 'encoder-model.int8.onnx', 'decoder_joint-model.int8.onnx')
            Remove-EmptyDirIfOwned $dir $modelsInfo.FullName
        } elseif (-not (Test-NotReparsePoint $modelsInfo)) {
            Add-Failure 'models'
        }
    } catch {
        Add-Failure 'models'
    }
}

Remove-OwnedRuntimeTree $dir (Join-Path $dir 'python')

if ($failed.Count -eq 0) {
    $cmdPath = Join-Path $dir 'Uninstall Chirpy.cmd'
    $scriptPath = Join-Path $dir 'uninstall.ps1'
    $canDelManifest = Test-CanRemoveOwnedFile $dir $manifestPath $manifestName
    $canDelCmd = Test-CanRemoveOwnedFile $dir $cmdPath 'Uninstall Chirpy.cmd'
    $canDelScript = Test-CanRemoveOwnedFile $dir $scriptPath 'uninstall.ps1'
    $canDelMarker = Test-CanRemoveOwnedFile $dir $markerPath $markerName
    if ($canDelManifest -and $canDelCmd -and $canDelScript -and $canDelMarker) {
        Remove-OwnedFile $dir $cmdPath 'Uninstall Chirpy.cmd'
        if ($failed.Count -eq 0) { Remove-OwnedFile $dir $scriptPath 'uninstall.ps1' }
        if ($failed.Count -eq 0) { Remove-OwnedFile $dir $markerPath $markerName }
        if ($failed.Count -eq 0) { Remove-OwnedFile $dir $manifestPath $manifestName }
    }
}

if ($failed.Count -gt 0) {
    Write-Host ("Could not remove all Chirpy items: " + ($failed -join ', '))
    if ((Test-Path -LiteralPath (Join-Path $dir 'uninstall.ps1') -PathType Leaf) -and
        (Test-Path -LiteralPath $markerPath -PathType Leaf)) {
        Write-Host 'Close any program using them and run uninstall.ps1 again. Unrelated files were kept.'
    } else {
        Write-Host 'Close any program using them and remove the remaining Chirpy items. Unrelated files were kept.'
    }
    exit 1
}

Remove-EmptyDirIfOwned $dir $dir
if (Test-Path -LiteralPath $dir) {
    Write-Host "Chirpy was removed. Unrelated files in $dir were kept."
} else {
    Write-Host 'Chirpy was removed.'
}
