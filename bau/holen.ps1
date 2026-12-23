# Lädt die mitgelieferten Fremdprogramme und prüft ihre Prüfsummen.
$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'
Set-Location (Split-Path $PSScriptRoot)
$tmp = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid()); New-Item -ItemType Directory $tmp | Out-Null
function Get-Checked($url, $hash, $file) {
    Invoke-WebRequest -UseBasicParsing $url -OutFile $file
    if ((Get-FileHash $file).Hash -ne $hash) { throw "Prüfsumme falsch: $url" }
}
Get-Checked 'https://codeberg.org/OpenRGB/OpenRGB/releases/download/release_1.1/OpenRGB_1.1_Windows_64_8e16de2.zip' '63291726c6fc84eb479ef2ee752e97e1187f6ce9c49fd27eee40ded588a8172a' "$tmp\openrgb.zip"
Get-Checked 'https://github.com/namazso/PawnIO.Modules/releases/download/0.2.12/release_0_2_12.zip' '09698897ce19b92f1043a2e322cfcf0b1fe823e0b576971b178a65244fb0af9d' "$tmp\module.zip"
New-Item -ItemType Directory -Force PawnIO | Out-Null
Get-Checked 'https://github.com/namazso/PawnIO.Setup/releases/download/2.2.0/PawnIO_setup.exe' '1f519a22e47187f70a1379a48ca604981c4fcf694f4e65b734aaa74a9fba3032' 'PawnIO\PawnIO_setup.exe'
Get-Checked 'https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/download/v0.9.6/LibreHardwareMonitor.zip' '086d9f1b5a99e643edc2cfaaac16051685b551e4c5ac0b32a57c58c0e529c001' "$tmp\lhm.zip"
Expand-Archive "$tmp\lhm.zip" "$tmp\lhm"
New-Item -ItemType Directory -Force LHM, webview2 | Out-Null
Get-ChildItem "$tmp\lhm\*.dll" -Exclude Aga.Controls.dll, OxyPlot*.dll, Microsoft.Win32.TaskScheduler.dll | Copy-Item -Destination LHM
# Microsoft ändert diese Datei laufend, deshalb zählt hier die Signatur statt einer festen Prüfsumme.
$wv = 'webview2\MicrosoftEdgeWebview2Setup.exe'
Invoke-WebRequest -UseBasicParsing 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' -OutFile $wv
$sig = Get-AuthenticodeSignature $wv
if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') { throw 'WebView2: Signatur ungültig' }
Expand-Archive -Force "$tmp\openrgb.zip" OpenRGB
Expand-Archive "$tmp\module.zip" "$tmp\module"
Copy-Item (Get-ChildItem "$tmp\module" -Recurse -Filter AMDFamily17.bin)[0].FullName PawnIO
