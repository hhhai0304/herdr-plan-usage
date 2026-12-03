#Requires -Version 7
<#
hc_usage.ps1 — the plan-usage line, where herdr-core has no tab bar to put it in.

herdr has a tab bar and a plugin surface; herdr-core has neither. What a
herdr-core terminal does have is its own title, which every client shows (the
Herdr app, Ovis, `hc ls`/`hc get`). So that is where the meter lives.

    hc_usage.ps1 start    start the watch terminal if it is not already up
    hc_usage.ps1 watch    keep a terminal whose title and body are the usage line
    hc_usage.ps1 once     refresh now and print the line (a task, an agent, a script)

The Windows twin of hc_usage.sh. Neither path fetches more often than the tool
allows: `bar` keeps a 5-minute floor per provider, `refresh` a 30-second one.
#>
[CmdletBinding()]
param([ValidateSet('start', 'watch', 'once')][string]$Command = 'watch')

$ErrorActionPreference = 'Stop'

# The tool pins its own output to UTF-8; PowerShell decodes a child's stdout with
# the console code page unless told otherwise, which turns the separator `·` into
# `┬╖` in the title a client shows.
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }
$OutputEncoding = [Text.Encoding]::UTF8

$Name = 'usage'
$PlanUsage = if ($env:PLAN_USAGE) { $env:PLAN_USAGE } else { Join-Path $PSScriptRoot 'plan_usage.py' }
$RefreshSeconds = if ($env:REFRESH_SECONDS) { [int]$env:REFRESH_SECONDS } else { 120 }

function Get-Hc {
	if ($env:TGA_HC_BIN) { return $env:TGA_HC_BIN }
	$local = Join-Path $env:LOCALAPPDATA 'Programs\herdr-core\herdr-core.exe'
	if (Test-Path $local) { return $local }
	foreach ($candidate in 'hc', 'herdr-core') {
		$found = Get-Command $candidate -ErrorAction SilentlyContinue
		if ($found) { return $found.Source }
	}
	throw 'herdr-core (hc) not found: set TGA_HC_BIN'
}

function Get-Python {
	foreach ($candidate in 'python', 'python3') {
		$found = Get-Command $candidate -ErrorAction SilentlyContinue
		if ($found) { return $found.Source }
	}
	throw 'python not found: install it or put it on PATH'
}

$Hc = Get-Hc
$Python = Get-Python

function Get-Line {
	$out = & $Python $PlanUsage bar 2>$null
	if ($out) { return ($out | Select-Object -Last 1) }
	return 'plan usage: no reading'
}

function Start-Watch {
	# One *live* terminal per core. A finished one still answers to the name, and
	# `hc get` also resolves a terminal of the same name on another machine
	# (`pi/t9`), so the address and the state are both checked.
	$addr = $null
	$state = $null
	try {
		$t = & $Hc get $Name --json 2>$null | ConvertFrom-Json
		$addr = $t.address
		$state = $t.state
	} catch { }
	if ($addr -and $addr -notmatch '/' -and $state -eq 'live') { return }
	& $Hc run --bg --name $Name --cwd $HOME --no-parent --no-notify --keep -- pwsh -NoProfile -File $PSCommandPath watch | Out-Null
}

function Watch {
	while ($true) {
		$line = Get-Line
		# OSC 0: the title a client renders as the tab.
		[Console]::Write("$([char]27)]0;$line$([char]7)")
		Clear-Host
		Write-Host $line
		Write-Host ''
		# `detail` is the panel's own body with its live footer dropped: this body only
		# repaints, so a peek at it shows the detail instead of keys it cannot take.
		foreach ($row in (& $Python $PlanUsage detail 2>$null)) { Write-Host $row }
		Write-Host ''
		Write-Host '  refresh: hc_usage.ps1 once'
		Start-Sleep -Seconds $RefreshSeconds
	}
}

switch ($Command) {
	'start' { Start-Watch }
	'watch' { Watch }
	'once' { & $Python $PlanUsage refresh 2>$null | Select-Object -Last 1 }
}
