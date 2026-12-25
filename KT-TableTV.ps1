# KT Table TV (CT1105-SB) one-click tool launcher for Windows 10/11 x64.
#
#   irm https://github.com/dasjjl-svg/KT_TABLE_TV/releases/latest/download/KT-TableTV.ps1 | iex
#
# Downloads the standalone one-click executable from the latest release, checks its SHA-256
# and starts it. This launcher only downloads and runs: it does not touch any disk and does
# not elevate. The executable asks before it writes to a USB drive.
# ASCII source with JSON-escaped Korean strings for Windows PowerShell 5.1 over HTTP.
#
# Environment: CT1105_RELEASE_TAG (use this tag), CT1105_RELEASE_BASE_URL (use this address),
#              CT1105_ONECLICK_HOME (work folder, default %USERPROFILE%\KT_TableTV_Data),
#              CT1105_NO_RUN=1 (download and verify only)
& {
    Set-StrictMode -Version 2.0
    $ErrorActionPreference = 'Stop'
    $RepoUrl = 'https://github.com/dasjjl-svg/KT_TABLE_TV'
    # Used when the latest release carries no executable. Raise it when publishing one under a new tag.
    $FallbackTag = 'v0.33-liveusb'
    $Asset = 'KT-TableTV-OneClick-Windows-x64.exe'
    $Words = ConvertFrom-Json -InputObject @'
{
  "Version": "Windows 10 \ub610\ub294 11(64\ube44\ud2b8)\uc5d0\uc11c PowerShell 5.1 \uc774\uc0c1\uc744 \uc0ac\uc6a9\ud558\uc138\uc694.",
  "ShaFetch": "\ub9b4\ub9ac\uc2a4\uc5d0\uc11c SHA-256 \ud30c\uc77c\uc744 \ubc1b\uc9c0 \ubabb\ud588\uc2b5\ub2c8\ub2e4. \uc778\ud130\ub137 \uc5f0\uacb0\uc744 \ud655\uc778\ud558\uc138\uc694.",
  "ShaFormat": "\ubc1b\uc740 SHA-256 \ud30c\uc77c\uc758 \ud615\uc2dd\uc774 \uc62c\ubc14\ub974\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4.",
  "Cached": "[KT-TableTV] \uc774\ubbf8 \ubc1b\uc740 \uc2e4\ud589\ud30c\uc77c\uc744 \uc0ac\uc6a9\ud569\ub2c8\ub2e4.",
  "Download": "[KT-TableTV] \uc6d0\ud074\ub9ad \uc2e4\ud589\ud30c\uc77c\uc744 \ubc1b\uace0 \uc788\uc2b5\ub2c8\ub2e4...",
  "ExeFetch": "\uc2e4\ud589\ud30c\uc77c\uc744 \ubc1b\uc9c0 \ubabb\ud588\uc2b5\ub2c8\ub2e4: {0}",
  "Hash": "SHA-256\uc774 \ub2e4\ub985\ub2c8\ub2e4 (\uae30\ub300\uac12 {0}, \uc2e4\uc81c {1}). \ub2e4\uc2dc \uc2e4\ud589\ud574 \uc8fc\uc138\uc694.",
  "Ready": "[KT-TableTV] \uc900\ube44\ud588\uc2b5\ub2c8\ub2e4. \uc2e4\ud589\ud558\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4: {0}"
}
'@

    if ($PSVersionTable.PSVersion -lt [version]'5.1' -or ![Environment]::Is64BitOperatingSystem -or
        [Environment]::OSVersion.Platform -ne 'Win32NT') { throw $Words.Version }
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $ProgressPreference = 'SilentlyContinue'

    function Get-Ct1105File([string]$Url, [string]$Path) {
        $part = "$Path.part"
        Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
        try {
            Invoke-WebRequest -Uri $Url -OutFile $part -UseBasicParsing
            Move-Item -LiteralPath $part -Destination $Path -Force
            return $true
        } catch {
            Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
            return $false
        }
    }
    function Get-Ct1105Hash([string]$Path) {
        return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    }

    $work = $env:CT1105_ONECLICK_HOME
    if (!$work) { $work = Join-Path $env:USERPROFILE 'KT_TableTV_Data' }
    $binDir = Join-Path $work 'bin'
    $exe = Join-Path $binDir $Asset
    $shaFile = "$exe.sha256"
    New-Item -ItemType Directory -Force -Path $binDir | Out-Null

    if ($env:CT1105_RELEASE_BASE_URL) { $bases = @($env:CT1105_RELEASE_BASE_URL) }
    elseif ($env:CT1105_RELEASE_TAG) { $bases = @("$RepoUrl/releases/download/$($env:CT1105_RELEASE_TAG)") }
    else { $bases = @("$RepoUrl/releases/latest/download", "$RepoUrl/releases/download/$FallbackTag") }
    $base = $null
    foreach ($candidate in $bases) {
        if (Get-Ct1105File "$candidate/$Asset.sha256" $shaFile) { $base = $candidate; break }
    }
    if (!$base) { throw $Words.ShaFetch }

    $expected = ((Get-Content -LiteralPath $shaFile -Raw).Trim() -split '\s+')[0].ToLowerInvariant()
    if ($expected -cnotmatch '^[0-9a-f]{64}$') { throw $Words.ShaFormat }

    if ((Test-Path -LiteralPath $exe -PathType Leaf) -and (Get-Ct1105Hash $exe) -eq $expected) {
        Write-Host $Words.Cached
    } else {
        Write-Host $Words.Download
        $new = "$exe.new"
        if (!(Get-Ct1105File "$base/$Asset" $new)) { throw ($Words.ExeFetch -f "$base/$Asset") }
        $actual = Get-Ct1105Hash $new
        if ($actual -ne $expected) {
            Remove-Item -LiteralPath $new -Force
            throw ($Words.Hash -f $expected, $actual)
        }
        Move-Item -LiteralPath $new -Destination $exe -Force
    }

    if ($env:CT1105_NO_RUN -eq '1') { Write-Host ($Words.Ready -f $exe); return }
    $env:CT1105_ONECLICK_HOME = $work
    & $exe @args
}
