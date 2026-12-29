; Inno Setup script of NovaCompte: per-user installation (no administrator rights) of the folder
; staged by packaging/build.ps1, which compiles it with:
;   ISCC.exe /DAppVersion=<VERSION> /DNumericVersion=<x.y.z> /DSourceDir=<staged folder> /DOutputDir=<dist>
;
; The data folder never lives in the installation folder (the application refuses one inside it),
; so the [InstallDelete] and [UninstallDelete] entries below only ever remove application code.
; Neither touches the data folder nor %APPDATA%\New Money (settings file and early logs).
; Each also checks that {app} held NovaCompte before this installation, or that the folder is
; new: a folder of the same name the user had there (folder page, or /DIR= in a silent
; installation, which skips NextButtonClick) is never deleted.

#ifndef AppVersion
  #error AppVersion is not defined: compile with packaging\build.ps1
#endif
#ifndef NumericVersion
  #define NumericVersion "0.0.0"
#endif
#ifndef SourceDir
  #error SourceDir is not defined: compile with packaging\build.ps1
#endif
#ifndef OutputDir
  #define OutputDir "."
#endif

[Setup]
; Fixed forever: a new version installed over an older one replaces it instead of adding a second entry.
AppId={{D1E97657-B255-49AD-9014-7EECF0BDD978}
AppName=NovaCompte
AppVersion={#AppVersion}
VersionInfoVersion={#NumericVersion}
DefaultDirName={localappdata}\Programs\NovaCompte
; The folder page shows at the first installation only: an update goes where the previous one is
; (UsePreviousAppDir, on by default). A folder browsed to gets "NovaCompte" appended
; (AppendDefaultDirName, on by default), and NextButtonClick refuses a folder that holds other
; files: [InstallDelete] and [UninstallDelete] may only ever touch NovaCompte's own code.
DisableDirPage=auto
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; An update closes the running NovaCompte (its pythonw.exe holds files of {app}\python) before replacing it.
CloseApplications=yes
CloseApplicationsFilter=*.exe,*.dll,*.pyd
RestartApplications=no
#if Ver >= EncodeVer(6, 7, 0)
; This installer never elevates; the mitigation would only be inherited by NovaCompte started at the end.
RedirectionGuard=no
#endif
SetupIconFile={#SourceDir}\launcher\assets\newmoney.ico
UninstallDisplayIcon={app}\launcher\assets\newmoney.ico
UninstallDisplayName=NovaCompte
OutputDir={#OutputDir}
OutputBaseFilename=NovaCompte-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

; The user picks the language; French, the first one, is offered whatever the language of Windows.
; An update offers the language of the previous installation (UsePreviousLanguage, on by default).
ShowLanguageDialog=yes
LanguageDetectionMethod=none

[Languages]
; The names are the codes NovaCompte reads in language.txt (see CurStepChanged).
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
fr.FolderNotEmpty=Ce dossier contient déjà d'autres fichiers. Choisissez un dossier vide ou un nouveau dossier : NovaCompte y installe son propre code et le remplace à chaque mise à jour.
en.FolderNotEmpty=This folder already holds other files. Choose an empty folder or a new one: NovaCompte installs its own code there and replaces it at each update.
fr.FolderNotWritable=Impossible d'écrire dans ce dossier sans droits administrateur. Choisissez un dossier de votre profil ou d'un autre disque, par exemple D:\NovaCompte.
en.FolderNotWritable=This folder cannot be written without administrator rights. Choose a folder of your profile or of another disk, for example D:\NovaCompte.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Shortcuts of the versions named New Money (3.0.0 and earlier): the new ones replace them.
Type: files; Name: "{autoprograms}\New Money.lnk"
Type: files; Name: "{autodesktop}\New Money.lnk"
; The code of the previous version goes first: no stale module or library is left next to the new ones.
Type: filesandordirs; Name: "{app}\python"; Check: IsOwnCodeFolder(ExpandConstant('{app}\python'))
Type: filesandordirs; Name: "{app}\backend"; Check: IsOwnCodeFolder(ExpandConstant('{app}\backend'))
Type: filesandordirs; Name: "{app}\frontend"; Check: IsOwnCodeFolder(ExpandConstant('{app}\frontend'))
Type: filesandordirs; Name: "{app}\launcher"; Check: IsOwnCodeFolder(ExpandConstant('{app}\launcher'))
Type: filesandordirs; Name: "{app}\docs"; Check: IsOwnCodeFolder(ExpandConstant('{app}\docs'))
Type: filesandordirs; Name: "{app}\money"; Check: IsOwnCodeFolder(ExpandConstant('{app}\money'))
Type: filesandordirs; Name: "{app}\licenses"; Check: IsOwnCodeFolder(ExpandConstant('{app}\licenses'))

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\NovaCompte"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\newmoney_launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\launcher\assets\newmoney.ico"
Name: "{autodesktop}\NovaCompte"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\newmoney_launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\launcher\assets\newmoney.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\newmoney_launcher.py"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,NovaCompte}"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; Compiled files Python may have written after the installation (they are not in the uninstall log).
Type: filesandordirs; Name: "{app}\python"; Check: IsOwnCodeFolder(ExpandConstant('{app}\python'))
Type: filesandordirs; Name: "{app}\backend"; Check: IsOwnCodeFolder(ExpandConstant('{app}\backend'))
Type: filesandordirs; Name: "{app}\launcher"; Check: IsOwnCodeFolder(ExpandConstant('{app}\launcher'))
Type: filesandordirs; Name: "{app}\money"; Check: IsOwnCodeFolder(ExpandConstant('{app}\money'))
Type: filesandordirs; Name: "{app}\licenses"; Check: IsOwnCodeFolder(ExpandConstant('{app}\licenses'))
Type: files; Name: "{app}\language.txt"
Type: dirifempty; Name: "{app}"

[Code]
var
  PreviousInstallFound: Boolean;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  // Just before [InstallDelete] runs: the checks use this answer, not the files being deleted.
  if CurStep = ssInstall then
    PreviousInstallFound := FileExists(ExpandConstant('{app}\launcher\newmoney_launcher.py'));
  // The language chosen here is the one of the first start (backend.app_settings.read_language), until the
  // user chooses another in NovaCompte. A failure only means a first start in French.
  if CurStep = ssPostInstall then
    SaveStringToFile(ExpandConstant('{app}\language.txt'), ActiveLanguage, False);
end;

// True when Folder may be deleted: {app} held NovaCompte before this installation, or Folder does
// not exist yet (this installation creates it). [UninstallDelete] entries are checked when they
// are recorded, right after [InstallDelete] and before [Files].
function IsOwnCodeFolder(Folder: String): Boolean;
begin
  Result := PreviousInstallFound or not DirExists(Folder);
end;

// True when Folder holds no file nor subfolder (or does not exist).
function IsEmptyFolder(Folder: String): Boolean;
var
  FindRec: TFindRec;
begin
  Result := True;
  if FindFirst(AddBackslash(Folder) + '*', FindRec) then
  try
    repeat
      if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
      begin
        Result := False;
        Exit;
      end;
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;

// True when this user can create files in Folder. A folder created for the test is removed again,
// so going back on the folder page leaves nothing behind.
function CanWriteIn(Folder: String): Boolean;
var
  Created: Boolean;
  Probe: String;
begin
  Created := not DirExists(Folder);
  Result := ForceDirectories(Folder);
  if not Result then
    Exit;
  Probe := AddBackslash(Folder) + 'newmoney-write-test.tmp';
  Result := SaveStringToFile(Probe, 'test', False);
  DeleteFile(Probe);
  if Created then
    RemoveDir(Folder);
end;

// Folder page: the installation folder must be new, empty or an earlier NovaCompte, and writable
// without administrator rights (this installer never asks for them).
function NextButtonClick(CurPageID: Integer): Boolean;
var
  Folder: String;
begin
  Result := True;
  if CurPageID <> wpSelectDir then
    Exit;
  Folder := WizardDirValue;
  if DirExists(Folder) and not FileExists(AddBackslash(Folder) + 'launcher\newmoney_launcher.py')
     and not IsEmptyFolder(Folder) then
  begin
    MsgBox(CustomMessage('FolderNotEmpty'), mbError, MB_OK);
    Result := False;
  end
  else if not CanWriteIn(Folder) then
  begin
    MsgBox(CustomMessage('FolderNotWritable'), mbError, MB_OK);
    Result := False;
  end;
end;
