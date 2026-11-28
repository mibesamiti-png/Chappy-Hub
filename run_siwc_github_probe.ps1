$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Set-Location -LiteralPath $root
$dir = Join-Path $root '.github-mcp-probe'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$zip = Join-Path $dir 'github-mcp-server_Windows_x86_64.zip'
Invoke-WebRequest -Uri 'https://github.com/github/github-mcp-server/releases/download/v2.1.0/github-mcp-server_Windows_x86_64.zip' -OutFile $zip
if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLower() -ne 'ddce274916ebf31346dee71a0ed3345e80cd36b060a0bfb8160db0afc411e9d3') { throw 'Official MCP archive hash mismatch' }
Expand-Archive -LiteralPath $zip -DestinationPath $dir -Force
$exes = @(Get-ChildItem -LiteralPath $dir -Recurse -File -Filter 'github-mcp-server.exe')
if ($exes.Count -ne 1) { throw 'Expected one official MCP executable' }
$python = Join-Path $root '.siwc-test\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Use existing SIWC probe directory' }
& $python -m pip install mcp==1.30.0
if ($LASTEXITCODE -ne 0) { throw 'MCP dependency install failed' }
& $python dev_siwc_github_probe.py --mcp-exe $exes[0].FullName
