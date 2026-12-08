; Inno Setup script for SpanishPracticeSetup.exe (built by
; .github/workflows/windows-installer.yml on a Windows runner).
; Per-user install: no administrator rights and no UAC prompt.
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{8E6F1D2A-5B3C-4F7E-9A1D-2C4B6E8F0A13}
AppName=Spanish Practice
AppVersion={#AppVersion}
AppPublisher=Trip Wagner
AppPublisherURL=https://github.com/TripWagnerClaudeCode/personal-spanish-oral
DefaultDirName={localappdata}\Programs\Spanish Practice
DefaultGroupName=Spanish Practice
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=SpanishPracticeSetup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\SpanishPractice.exe
UninstallDisplayName=Spanish Practice
; the models are already compressed: fast compression, no solid archive
Compression=lzma2/fast
SolidCompression=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
CloseApplications=yes

[Files]
Source: "..\dist\SpanishPractice\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[InstallDelete]
; an update replaces the whole app folder (progress and settings live elsewhere)
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\Spanish Practice"; Filename: "{app}\SpanishPractice.exe"; AppUserModelID: "SpanishOral.Practice"
Name: "{autodesktop}\Spanish Practice"; Filename: "{app}\SpanishPractice.exe"; AppUserModelID: "SpanishOral.Practice"

[Run]
Filename: "{app}\SpanishPractice.exe"; Description: "Open Spanish Practice now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; voice clips the app made (progress and settings in %LOCALAPPDATA%\Spanish Practice are kept)
Type: filesandordirs; Name: "{app}\_internal\cache"
