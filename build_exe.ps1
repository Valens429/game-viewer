# Genera dist\RPGMakerViewer.exe (un solo archivo). Requiere la interfaz compilada (web\npm run build).
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
& "$root\.venv\Scripts\python" -m pip install -q pyinstaller
Push-Location "$root\core"
& "$root\.venv\Scripts\python" -m PyInstaller --noconfirm --onefile --name RPGMakerViewer --paths . `
  --add-data "$root\core\rmview\web_dist;rmview/web_dist" `
  --icon "$root\assets\icon.ico" `
  --collect-submodules uvicorn --hidden-import multipart `
  --distpath "$root\dist" --workpath "$root\build" --specpath "$root\build" launcher.py
Pop-Location
