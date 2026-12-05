$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
& '.\.venv\Scripts\python.exe' -B -u '.\open-source-gaze\hybrid\app.py'
