$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot
$root = Join-Path ([IO.Path]::GetTempPath()) ('tutorial-doctor-demo-' + [guid]::NewGuid())
$repo = Join-Path $root repo
$state = Join-Path $root state
$doc = Join-Path $repo tutorial.md
$mock = Join-Path $root mock.json
New-Item -ItemType Directory -Path $repo | Out-Null
[IO.File]::WriteAllText($doc, ('# Tutorial' + "`n`n" + '```python' +
    "`nvalue = 1`nassert value == 2`n" + '```' + "`n"))
[IO.File]::WriteAllText($mock, '{"replacements":[{"block_id":1,"new_source":"value = 2\nassert value == 2"}],"rationale":"Demo","citations":[]}')

function Invoke-Step([int]$Expected, [string]$Program, [string[]]$Arguments) {
    $result = & $Program @Arguments
    $code = $LASTEXITCODE
    Write-Host "$Program $($Arguments -join ' ') -> $code"
    if ($code -ne $Expected) { throw "Expected exit $Expected, got $code" }
    $result
}

Push-Location $root
try {
    Invoke-Step 0 git @('-C', $repo, 'init', '-q')
    Invoke-Step 0 git @('-C', $repo, 'config', 'core.autocrlf', 'false')
    Invoke-Step 0 git @('-C', $repo, 'add', 'tutorial.md')
    Invoke-Step 0 git @('-C', $repo, '-c', 'user.name=Demo', '-c',
        'user.email=demo@example.invalid', 'commit', '-qm', 'Demo input')
    $before = (Get-FileHash -LiteralPath $doc).Hash.ToLowerInvariant()
    $cli = @('run', '--project', $project, '--locked', 'tutorial-doctor')
    Invoke-Step 0 uv ($cli + @('doctor'))
    Invoke-Step 1 uv ($cli + @('check', $doc, '--repo', $repo))
    $pending = Invoke-Step 3 uv ($cli + @('heal', $doc, '--repo', $repo, '--model',
        'mock', '--mock-response', $mock, '--state-dir', $state)) | ConvertFrom-Json
    $job = $pending.job_id
    $patch = Join-Path $pending.artifacts 'fix.patch'
    Invoke-Step 0 uv ($cli + @('diff', $job, '--state-dir', $state))
    Write-Host "Audit report $(Join-Path $pending.artifacts 'report.html')"
    Invoke-Step 0 uv ($cli + @('approve', $job, '--accept', '--state-dir', $state))
    if ((Get-FileHash $doc).Hash.ToLowerInvariant() -ne $before) {
        throw 'Approval changed the source document'
    }
    Invoke-Step 0 uv ($cli + @('apply', $job, '--state-dir', $state))
    $after = (Get-FileHash $doc).Hash.ToLowerInvariant()
    if ($after -ne $pending.binding.result_hash) { throw 'Applied hash mismatch' }
    Invoke-Step 0 uv ($cli + @('check', $doc, '--repo', $repo))
    Push-Location $repo
    try {
        Copy-Item -LiteralPath $doc -Destination (Join-Path $root 'tutorial.applied.md')
        Invoke-Step 0 git @('apply', '--reverse', '--check', $patch)
        Invoke-Step 0 git @('apply', '--reverse', $patch)
    } finally { Pop-Location }
    $restored = (Get-FileHash $doc).Hash.ToLowerInvariant()
    if ($restored -ne $before) { throw 'Rollback hash mismatch' }
    Write-Host "SHA-256 original=$before applied=$after restored=$restored"
} finally { Pop-Location }
