; Installer recipe (Inno Setup 6). Build: ISCC packaging\installer.iss after PyInstaller.
#define AppName "Take Cutter"
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6C3E1F7A-5B2D-4E8A-9C41-7A2B5D9E3F10}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=johntsunami
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Take-Cutter-Setup-{#AppVersion}
SetupIconFile=..\takecutter\assets\icon.ico
UninstallDisplayIcon={app}\Take Cutter.exe
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Put a Take Cutter shortcut on my desktop"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\Take Cutter\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\Take Cutter.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Take Cutter.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Take Cutter.exe"; Description: "Open Take Cutter now"; Flags: nowait postinstall skipifsilent
; after an update started from inside the app (Update button), open it again by itself
Filename: "{app}\Take Cutter.exe"; Flags: nowait; Check: IsAppUpdate

[Code]
function IsAppUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;
