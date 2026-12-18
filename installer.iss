#define AppDisplayName "AI Dubber Studio"
#ifndef MyAppVersion
#define MyAppVersion "1.0.0"
#endif
#define AppExeName "AIDubberStudio.exe"
#define SourceDistDir "dist\AIDubberStudio"

[Setup]
AppId={{9A669D85-26BB-4A30-B553-AB7FF26C1148}
AppName={#AppDisplayName}
AppVersion={#MyAppVersion}
AppPublisher=AI Dubber Studio
DefaultDirName={localappdata}\Programs\AIDubberStudio
DefaultGroupName={#AppDisplayName}
PrivilegesRequired=lowest
OutputDir=installer_out
OutputBaseFilename=Setup_AIDubberStudio_v{#MyAppVersion}
SetupIconFile=assets\icon.ico
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#AppExeName}

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "{#SourceDistDir}\{#AppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDistDir}\*"; DestDir: "{app}"; Excludes: "{#AppExeName},temp\*,output\*,input\*,config\settings.json"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
Name: "{app}\config"
Name: "{app}\input"
Name: "{app}\output"
Name: "{app}\temp"
Name: "{app}\presets"
Name: "{app}\series"
Name: "{app}\voices"

[Icons]
Name: "{autoprograms}\AI Dubber Studio"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\{#AppExeName}"
Name: "{autodesktop}\AI Dubber Studio"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch AI Dubber Studio"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\temp"
