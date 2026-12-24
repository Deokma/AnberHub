$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
python -m venv build/link-venv
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$py = 'build/link-venv/Scripts/python.exe'
& $py -m pip install -r link/requirements.txt 'pyinstaller==6.22.3'
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $py -m unittest discover -s tests -p "test_link*.py"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $py tests/check_link_visual.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $py tests/check_link_profile.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $py tests/check_link_workflow.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $py tests/check_link_sftp.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $py -m PyInstaller --noconfirm --onefile --windowed --name AnberHubLink --add-data ((Resolve-Path "link/artwork").Path + ":artwork") --distpath build/link-nxe-exe --workpath build/link-nxe-pyinstaller --specpath build/link-nxe-pyinstaller link/AnberHubLink.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$process = Start-Process -FilePath (Resolve-Path "build/link-nxe-exe/AnberHubLink.exe") -ArgumentList "--self-test" -WindowStyle Hidden -Wait -PassThru
exit $process.ExitCode
