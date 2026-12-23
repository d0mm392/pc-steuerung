; Version wird beim Bauen mit /DVersion=x.y.z übergeben
[Setup]
AppId={{6B0E2B5C-6F0B-4C39-9D0A-3B1D5B7A51C2}
AppName=PC-Steuerung
AppVersion={#Version}
AppPublisher=PC-Steuerung
MinVersion=10.0.17763
DefaultDirName={autopf}\PC-Steuerung
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AppMutex=PC-Steuerung-Einzelinstanz
OutputDir=..\ausgabe
OutputBaseFilename=PC-Steuerung-Setup-{#Version}
SetupIconFile=symbol.ico
UninstallDisplayIcon={app}\PC-Steuerung.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Types]
Name: "voll"; Description: "Vollständig (empfohlen)"
Name: "eigen"; Description: "Auswahl"; Flags: iscustom

[Components]
Name: "programm"; Description: "PC-Steuerung"; Types: voll eigen; Flags: fixed
Name: "openrgb"; Description: "OpenRGB 1.1: Beleuchtung von RAM, Mainboard, Lüftern, Tastatur"; Types: voll
Name: "sensoren"; Description: "LibreHardwareMonitor 0.9.6: Temperaturen und Mainboard-Lüfter"; Types: voll
Name: "pawnio"; Description: "PawnIO 2.2.0: signierter Treiber für RAM, CPU und Mainboard"; Types: voll; ExtraDiskSpaceRequired: 1000000
Name: "webview"; Description: "Microsoft WebView2: Anzeige des Fensters (nur falls es fehlt)"; Types: voll eigen; Flags: fixed

[Tasks]
Name: "desktop"; Description: "Symbol auf dem Desktop anlegen"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\PC-Steuerung\*"; DestDir: "{app}"; Excludes: "\LHM"; Flags: recursesubdirs ignoreversion; Components: programm
Source: "..\OpenRGB\*"; DestDir: "{app}\OpenRGB"; Flags: recursesubdirs ignoreversion; Components: openrgb
Source: "..\LHM\*"; DestDir: "{app}\LHM"; Flags: ignoreversion; Components: sensoren
Source: "..\webview2\MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: WebViewMissing
Source: "..\PawnIO\AMDFamily17.bin"; DestDir: "{app}\PawnIO"; Flags: ignoreversion
Source: "..\PawnIO\PawnIO_setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: PawnIOMissing; Components: pawnio
Source: "..\LIZENZEN.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\PC-Steuerung"; Filename: "{app}\PC-Steuerung.exe"
Name: "{autodesktop}\PC-Steuerung"; Filename: "{app}\PC-Steuerung.exe"; Tasks: desktop

[Run]
Filename: "{tmp}\PawnIO_setup.exe"; Parameters: "-install -silent"; StatusMsg: "PawnIO wird installiert"; Check: PawnIOMissing; Components: pawnio
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "Microsoft WebView2 wird geladen und installiert"; Check: WebViewMissing
Filename: "{app}\PC-Steuerung.exe"; Description: "PC-Steuerung starten"; Flags: nowait postinstall skipifsilent runascurrentuser
Filename: "{app}\PC-Steuerung.exe"; Flags: nowait runascurrentuser; Check: RestartWanted

[UninstallRun]
Filename: "{sys}\schtasks.exe"; Parameters: "/delete /f /tn ""PC-Steuerung"""; Flags: runhidden; RunOnceId: "Autostart"

[Code]
function PawnIOMissing: Boolean;
begin
  Result := not FileExists(ExpandConstant('{commonpf64}\PawnIO\PawnIOLib.dll'));
end;

function WebViewMissing: Boolean;
var
  Key, Version: String;
begin
  Key := 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result := not (RegQueryStringValue(HKLM32, 'SOFTWARE\' + Key, 'pv', Version) or
    RegQueryStringValue(HKCU, 'Software\' + Key, 'pv', Version)) or (Version = '') or (Version = '0.0.0.0');
end;

function RestartWanted: Boolean;
begin
  Result := ExpandConstant('{param:NEUSTART|0}') = '1';
end;
