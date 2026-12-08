; Installateur Inno Setup pour SFTP Explorer
; Compilé par build.ps1 (ISCC /DAppVersion=x.y.z)

#ifndef AppVersion
  #define AppVersion "3.0.0"
#endif
#define AppName "SFTP Explorer"
#define AppExe "SFTP Explorer.exe"

[Setup]
AppId={{6E1C9A52-7F4B-4E1D-9B6A-5F3C2A8D4E71}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=ZOX
AppPublisherURL=https://github.com/ZeRwYXX/sftp-explorer
AppSupportURL=https://github.com/ZeRwYXX/sftp-explorer/issues
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=SFTP-Explorer-Setup-{#AppVersion}
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\SFTP Explorer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM ""{#AppExe}"""; Flags: runhidden; RunOnceId: "KillApp"

[Registry]
; Retire l'entrée « démarrer avec Windows » à la désinstallation
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "SFTPExplorer"; Flags: uninsdeletevalue dontcreatekey
