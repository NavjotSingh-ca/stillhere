; The Windows installer. It needs no administrator: it installs for the current user.
;   iscc /DVersion=0.4.0 packaging\windows.iss
[Setup]
AppId={{6B0F0C52-3C0E-4B5A-9B7E-5C1D7E0A4F11}
AppName=stillhere
AppVersion={#Version}
AppPublisher=Navjot Singh
AppPublisherURL=https://github.com/NavjotSingh-ca/stillhere
DefaultDirName={localappdata}\Programs\stillhere
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..
OutputBaseFilename=stillhere-windows-setup
SetupIconFile=..\build\icon.ico
UninstallDisplayIcon={app}\stillhere.exe
LicenseFile=..\LICENSE
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=yes

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\stillhere\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\stillhere"; Filename: "{app}\stillhere.exe"
Name: "{userdesktop}\stillhere"; Filename: "{app}\stillhere.exe"; Tasks: desktop

[Tasks]
Name: desktop; Description: "Put an icon on the desktop"

[Run]
Filename: "{app}\stillhere.exe"; Description: "Open stillhere"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; Nothing may be left behind that starts a program that is gone.
Filename: "{app}\stillhere.exe"; Parameters: "weekly off"; RunOnceId: "weekly"; Flags: runhidden
