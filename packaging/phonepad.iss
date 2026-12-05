; Inno Setup recipe for the PhonePad installer. Built by build.bat.
#define AppName "PhonePad"
; AppVersion comes from server.py (build.bat and the GitHub build pass it in).
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define DriverExe "ViGEmBus_1.22.0_x64_x86_arm64.exe"

[Setup]
AppId={{8F3C2A51-6D4E-4B7A-9E21-5C0B7D3F9A10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Naman Surve
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Admin is only needed to install into Program Files (where normal programs can't tamper
; with it), add the firewall rule and install the driver. PhonePad itself runs as you.
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=PhonePad-Setup-{#AppVersion}
SetupIconFile=..\desktop\assets\icon.ico
UninstallDisplayIcon={app}\PhonePad.exe
UninstallDisplayName={#AppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
AppMutex=PhonePadSingleInstance
CloseApplications=yes

[Tasks]
Name: "driver"; Description: "Install the ViGEmBus controller driver (needed for Xbox controller mode)"; Check: not DriverInstalled
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\PhonePad\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\driver\{#DriverExe}"; DestDir: "{app}\driver"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\PhonePad.exe"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\PhonePad.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\driver\{#DriverExe}"; StatusMsg: "Installing the controller driver..."; Tasks: driver; Flags: waituntilterminated
; Firewall: allow only PhonePad.exe, only its ports, only from devices on the same local network.
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""PhonePad"""; Flags: runhidden waituntilterminated
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""PhonePad"" dir=in action=allow program=""{app}\PhonePad.exe"" protocol=TCP localport=8765-8774 remoteip=LocalSubnet enable=yes"; Flags: runhidden waituntilterminated
Filename: "{app}\PhonePad.exe"; Description: "Start PhonePad"; Flags: nowait postinstall skipifsilent runasoriginaluser
; After an in-app update (silent install), start PhonePad again by itself.
Filename: "{app}\PhonePad.exe"; Flags: nowait runasoriginaluser; Check: WizardSilent

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""PhonePad"""; Flags: runhidden; RunOnceId: "RemoveFirewallRule"

[Code]
function DriverInstalled: Boolean;
begin
  Result := RegKeyExists(HKLM, 'SYSTEM\CurrentControlSet\Services\ViGEmBus');
end;
