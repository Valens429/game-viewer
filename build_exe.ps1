# Genera dist\RPGMakerViewer.exe (un solo archivo). Requiere la interfaz compilada (web\npm run build).
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$ErrorActionPreference = "Continue"  # pip escribe avisos en stderr, que en PowerShell 5.1 cortan el script
& "$root\.venv\Scripts\python" -m pip install -q pyinstaller
$ErrorActionPreference = "Stop"
Push-Location "$root\core"
$ErrorActionPreference = "Continue"  # PyInstaller también escribe su progreso en stderr
& "$root\.venv\Scripts\python" -m PyInstaller --noconfirm --onefile --name RPGMakerViewer --paths . `
  --add-data "$root\core\rmview\web_dist;rmview/web_dist" `
  --icon "$root\assets\icon.ico" `
  --collect-submodules uvicorn --hidden-import multipart `
  --distpath "$root\dist" --workpath "$root\build" --specpath "$root\build" launcher.py
$code = $LASTEXITCODE
$ErrorActionPreference = "Stop"
Pop-Location
if ($code -ne 0) { throw "PyInstaller falló (código $code)" }
