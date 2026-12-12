; Reel Studio installer (built by GitHub Actions with Inno Setup)
#ifndef Version
  #define Version "0.0.0"
#endif
[Setup]
AppId={{8C3B7E2A-5D41-4F0B-9A6E-5EE1570D1001}
AppName=Reel Studio
AppVersion={#Version}
AppPublisher=7coran
AppPublisherURL=https://github.com/7coran/reel-studio
DefaultDirName={localappdata}\Programs\Reel Studio
DefaultGroupName=Reel Studio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=Reel-Studio-Setup
SetupIconFile=launcher\icon.ico
UninstallDisplayIcon={app}\Reel Studio.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "Reel Studio.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "uv.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "Reel Studio UI.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "How to use.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "Quick start.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "Third-party notices.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "Troubleshoot (console).bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "__pycache__\*,*.pyc"

[InstallDelete]
; old code from a previous version (settings, clips and voices live elsewhere and are kept)
Type: filesandordirs; Name: "{app}\app\reelstudio"

[Icons]
Name: "{group}\Reel Studio"; Filename: "{app}\Reel Studio.exe"
Name: "{group}\How to use"; Filename: "{app}\How to use.txt"
Name: "{group}\Quick start"; Filename: "{app}\Quick start.txt"
Name: "{userdesktop}\Reel Studio"; Filename: "{app}\Reel Studio.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Desktop shortcut"

[Run]
Filename: "{app}\Reel Studio.exe"; Description: "Start Reel Studio"; Flags: nowait postinstall skipifsilent
; an update from inside Reel Studio runs silently: start it again afterwards
Filename: "{app}\Reel Studio.exe"; Flags: nowait; Check: WizardSilent
