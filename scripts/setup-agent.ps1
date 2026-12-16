# Installs the bridge and the openJiuwen computer-use agent it drives (Windows).
param([string]$CuDir = "$env:USERPROFILE\.openskydive\computer-use")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw "uv is needed: https://docs.astral.sh/uv/" }
# The default checkout is kept at the commit in scripts\computer-use.ref, the one the installers ship.
# A checkout passed as -CuDir is used as it is.
function CuValue([string]$key) {
  ((Get-Content (Join-Path $PSScriptRoot "computer-use.ref")) | Where-Object { $_ -match "^$key=" }) -replace "^$key=", ""
}
$CuRepo = CuValue "repo"
$CuRef = CuValue "ref"
function FetchRef {
  git -C $CuDir fetch -q --depth 1 $CuRepo $CuRef; if ($LASTEXITCODE) { throw "Fetching computer-use failed." }
  git -C $CuDir checkout -q FETCH_HEAD; if ($LASTEXITCODE) { throw "Checking out computer-use failed." }
}
# Test-Path is true for a git worktree's .git file too.
if (-not (Test-Path "$CuDir\.git")) {
  if ((Test-Path $CuDir) -and (Get-ChildItem -Force $CuDir | Select-Object -First 1)) {
    throw "$CuDir is not a git checkout and is not empty, so computer-use is not fetched into it. Name an empty folder or a computer-use checkout."
  }
  New-Item -ItemType Directory -Force $CuDir | Out-Null
  git init -q $CuDir; if ($LASTEXITCODE) { throw "git init failed." }
  FetchRef
} elseif ((git -C $CuDir rev-parse HEAD) -ne $CuRef) {
  if ($PSBoundParameters.ContainsKey("CuDir")) {
    Write-Host "Note: $CuDir is not at computer-use $($CuRef.Substring(0, 7)), the commit openSkydive is tested with; using it as it is."
  } elseif (git -C $CuDir status --porcelain --untracked-files=no) {
    throw "$CuDir has changes of its own, so it is not moved to computer-use $($CuRef.Substring(0, 7)). Keep them by passing -CuDir $CuDir; or remove it to start over."
  } else {
    Write-Host "Moving $CuDir to computer-use $($CuRef.Substring(0, 7)), the commit openSkydive is tested with."
    FetchRef
  }
}
Push-Location "$Root\bridge"
if (-not (Test-Path .venv)) { uv venv --python 3.12 }
uv pip install --python .venv -e ".[dev,mcp]" -e "$CuDir[agent]" opentelemetry-exporter-otlp-proto-common
Push-Location $CuDir; & "$Root\bridge\.venv\Scripts\computer-use-build.exe"; Pop-Location
Pop-Location
Write-Host "Done."
