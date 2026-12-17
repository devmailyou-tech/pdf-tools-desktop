; Installateur Windows de PDF Tools Desktop (Inno Setup 6 : https://jrsoftware.org/isinfo.php)
; Compilation :  iscc packaging\installer.iss    (après python packaging\build.py)

#define AppName "PDF Tools Desktop"
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#define AppExe "PDF Tools Desktop.exe"

[Setup]
AppId={{8A286DE1-4068-40E2-BB50-0F632256DC8A}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=PDF Tools Desktop
DefaultDirName={autopf}\PDF Tools Desktop
DefaultGroupName=PDF Tools Desktop
UninstallDisplayIcon={app}\{#AppExe}
SetupIconFile=icon.ico
OutputDir=..\dist
OutputBaseFilename=PDF-Tools-Desktop-Setup-{#AppVersion}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
; Minimum exigé par Qt 6 : Windows 10 version 1809
MinVersion=10.0.17763
ArchitecturesInstallIn64BitMode=x64compatible
; Installation possible sans droits administrateur (pour l'utilisateur courant)
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ChangesAssociations=yes

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "openwith"; Description: "Proposer PDF Tools Desktop dans « Ouvrir avec » pour les fichiers PDF"; GroupDescription: "Intégration :"

[Files]
Source: "..\dist\PDF Tools Desktop\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\PDF Tools Desktop"; Filename: "{app}\{#AppExe}"
Name: "{group}\Désinstaller PDF Tools Desktop"; Filename: "{uninstallexe}"
Name: "{autodesktop}\PDF Tools Desktop"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; « Ouvrir avec » sans remplacer le lecteur PDF par défaut de l'utilisateur
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""; Flags: uninsdeletekey; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithList\{#AppExe}"; ValueType: string; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,PDF Tools Desktop}"; Flags: nowait postinstall skipifsilent
