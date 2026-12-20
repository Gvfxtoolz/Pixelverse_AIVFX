; Inno Setup 6 script. Build with:  iscc installer\PixelVerseStudio.iss   (after pyinstaller)
#define AppName "PixelVerse Studio"
#define AppVer  "0.2.0-alpha.1"
[Setup]
AppId={{6F0B6A6E-6C5B-4B2D-9E55-0C1A5D3A7A11}
AppName={#AppName}
AppVersion={#AppVer}
AppPublisher=PixelVerse Studio
DefaultDirName={autopf}\PixelVerse Studio
DefaultGroupName=PixelVerse Studio
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist_installer
OutputBaseFilename=PixelVerseStudio-Setup-{#AppVer}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\PixelVerseStudio.exe
DisableProgramGroupPage=yes
[Files]
Source: "..\dist\PixelVerseStudio\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
[Icons]
Name: "{autoprograms}\PixelVerse Studio"; Filename: "{app}\PixelVerseStudio.exe"
Name: "{autodesktop}\PixelVerse Studio"; Filename: "{app}\PixelVerseStudio.exe"; Tasks: desktopicon
[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; Flags: unchecked
Name: "installpython"; Description: "Install Python 3.11 with winget (about 30 MB; the app needs it to build its tools environment)"; Check: not Py311Present
[Run]
Filename: "{cmd}"; Parameters: "/c winget install -e --id Python.Python.3.11 --silent --accept-package-agreements --accept-source-agreements"; StatusMsg: "Installing Python 3.11 (needs internet)..."; Flags: runhidden waituntilterminated; Tasks: installpython
Filename: "{app}\PixelVerseStudio.exe"; Description: "Start PixelVerse Studio"; Flags: nowait postinstall skipifsilent
[Code]
function Py311Present(): Boolean;
var v: String;
begin
  Result := RegQueryStringValue(HKCU, 'Software\Python\PythonCore\3.11\InstallPath', '', v)
         or RegQueryStringValue(HKLM, 'SOFTWARE\Python\PythonCore\3.11\InstallPath', '', v);
end;
function WebView2Present(): Boolean;
var v: String;
begin
  Result := RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v)
         or RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v);
end;
procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and (not WebView2Present()) then
    MsgBox('The Microsoft Edge WebView2 runtime was not found. Windows 11 includes it; on Windows 10 install it from https://developer.microsoft.com/microsoft-edge/webview2/ . Without it the app opens in your web browser instead.', mbInformation, MB_OK);
end;
// The user's workspace (shots, renders, settings) lives in Documents\PixelVerse and is never touched by the uninstaller.
