$ErrorActionPreference = 'Stop'
$base = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop = [Environment]::GetFolderPath('Desktop')

$version = '0.0.0'
$updaterText = Get-Content -Raw -Path (Join-Path $base 'updater.py')
$versionMatch = [regex]::Match($updaterText, 'CURRENT_VERSION\s*=\s*"([0-9.]+)"')
if ($versionMatch.Success) {
    $version = $versionMatch.Groups[1].Value
}

# "kinako-chan tool" in Japanese, built from code points to avoid encoding issues
$toolName = -join [char[]](0x304d,0x306a,0x3053,0x3061,0x3083,0x3093,0x30c4,0x30fc,0x30eb)
$shortcutName = $toolName + 'v' + $version + '.lnk'
$shortcutPath = Join-Path $desktop $shortcutName

$old = Join-Path $desktop 'kinako-tool.lnk'
if (Test-Path $old) { Remove-Item $old }

$pythonw = Get-Command pythonw -ErrorAction SilentlyContinue
if ($pythonw) {
    $target = $pythonw.Source
} else {
    $target = (Get-Command python).Source
}

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $target
$shortcut.Arguments = '"' + (Join-Path $base 'kinako_tool.py') + '"'
$shortcut.WorkingDirectory = $base
$shortcut.IconLocation = Join-Path $base 'assets\kinako.ico'
$shortcut.Description = $toolName
$shortcut.Save()

Write-Host ('Desktop shortcut created: ' + $shortcutName)
