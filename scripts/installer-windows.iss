#define AppVersion GetEnv("APP_VERSION")
#define SourceDir GetEnv("SOURCE_DIR")
#define OutputDir GetEnv("OUTPUT_DIR")

[Setup]
AppId={{A7D7E4F1-8F5B-4C7D-9A6B-2C8F1A3E5D70}
AppName=Akagi
AppVersion={#AppVersion}
AppPublisher=Akagi
DefaultDirName={localappdata}\Programs\Akagi
DefaultGroupName=Akagi
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
WizardStyle=modern
UninstallDisplayIcon={app}\akagi.exe
OutputDir={#OutputDir}
OutputBaseFilename=Akagi-{#AppVersion}-windows-x64-setup
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"
Name: "chinesesimp"; MessagesFile: "{#SourcePath}\Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Akagi"; Filename: "{app}\akagi.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\Akagi"; Filename: "{app}\akagi.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\akagi.exe"; Description: "Launch Akagi"; Flags: postinstall nowait skipifsilent
