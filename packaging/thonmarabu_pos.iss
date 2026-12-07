#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{B60F60D4-5C8D-4B24-AC1E-05B1AB448AE5}
AppName=THONMARABU SUVIGAARA UNAVAGAM POS
AppVersion={#AppVersion}
AppPublisher=THONMARABU SUVIGAARA UNAVAGAM
DefaultDirName={autopf}\ThonmarabuPOS
DefaultGroupName=THONMARABU POS
UninstallDisplayIcon={app}\ThonmarabuPOS.exe
OutputDir=..\dist\installer
OutputBaseFilename=ThonmarabuPOS_Setup
SetupIconFile=..\assets\thonmarabu_pos.ico
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
Uninstallable=yes
DisableProgramGroupPage=yes
UsePreviousAppDir=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "..\dist\ThonmarabuPOS\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\THONMARABU POS"; Filename: "{app}\ThonmarabuPOS.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\THONMARABU POS"; Filename: "{app}\ThonmarabuPOS.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\ThonmarabuPOS.exe"; Description: "Launch THONMARABU POS"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent
