; RedactStudio installer (Inno Setup 6). Built by build\release.py, which passes:
;   /DAppVersion=<version.VERSION, see version.py>  /DSourceDir=<the built app folder>  /DRoot=<the project folder>  /DOutDir=<where to write>
; Installs for the current user (default) or for all users (Windows' standard choice). Optional extras, all off by
; default: a desktop shortcut, "Redact with RedactStudio" in the right-click menu, and "Open with" for photos and
; videos. Registry entries are written only here (per-user when installed per-user) and removed by the uninstaller.
; Uninstalling always removes the settings; saved photos and videos (Pictures\RedactStudio, Videos\RedactStudio)
; only if the user ticks "Also delete my saved photos and videos" (unticked by default).

#ifndef AppVersion
  #define AppVersion "1.3.0"
#endif
#ifndef Root
  #define Root "..\.."
#endif
#ifndef SourceDir
  #define SourceDir Root + "\dist\RedactStudio"
#endif
#ifndef OutDir
  #define OutDir Root + "\dist\release"
#endif
; /DCaptions=<the captions model folder> builds the installer with the "Captions and speech tools" part (ticked by
; default). Without it: the smaller installer, without captions (build\release.py makes both).
; /DCuda=<a folder of NVIDIA's CUDA libraries> (with /DCaptions only) adds the optional part "Faster captions on NVIDIA
; graphics": ticked only when this computer has an NVIDIA driver (nvcuda.dll), installed to _internal\cuda, where
; engine\transcribe.py looks for it. build\release.py adds it only with REDACTSTUDIO_CUDA=1 (NVIDIA's licence terms
; must be accepted first).
#define AppName "RedactStudio"
#define AppExe "RedactStudio.exe"
#define Art Root + "\build\installer\art"

[Setup]
AppId={{9D0F03F1-582F-4284-985F-A3902EB4D17C}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=The RedactStudio authors
AppCopyright=© 2026 The RedactStudio authors
VersionInfoVersion={#AppVersion}
VersionInfoCompany=The RedactStudio authors
VersionInfoDescription={#AppName} {#AppVersion} Setup
VersionInfoProductName={#AppName}
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
SetupIconFile={#Root}\assets\RedactStudio.ico
WizardStyle=modern
WizardImageFile={#Art}\wizard_164.bmp,{#Art}\wizard_246.bmp,{#Art}\wizard_328.bmp
WizardSmallImageFile={#Art}\small_55.bmp,{#Art}\small_83.bmp,{#Art}\small_110.bmp
WizardImageBackColor=$F7F6F4
LicenseFile={#Root}\THIRD-PARTY-NOTICES.txt
OutputDir={#OutDir}
#ifdef Captions
  #ifdef Cuda
OutputBaseFilename={#AppName}-{#AppVersion}-Setup-NVIDIA
  #else
OutputBaseFilename={#AppName}-{#AppVersion}-Setup
  #endif
#else
OutputBaseFilename={#AppName}-{#AppVersion}-Setup-NoCaptions
#endif
Compression=lzma2/max
SolidCompression=yes
ChangesAssociations=yes
CloseApplications=yes
; The uninstaller removes the user's settings (and, if ticked, the saved photos and videos); for an all-users
; install that is the data of the user who runs the uninstaller
UsedUserAreasWarning=no
; Code signing goes here later (SignTool=...); this build is not signed.

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
LicenseLabel=RedactStudio is open source (GNU GPL version 3 or later). It is built with the open-source parts listed below, each under its own licence.
LicenseLabel3=Please read the notices below. You must accept them to install.
ConfirmUninstall=Remove %1 and its settings now?%n%nYour saved photos and videos stay where they are, unless you ticked "Also delete my saved photos and videos".

#ifdef Captions
[Types]
Name: "full"; Description: "Full installation (with captions)"
Name: "compact"; Description: "Without captions (about 1.5 GB smaller)"
Name: "custom"; Description: "Custom installation"; Flags: iscustom

[Components]
Name: "main"; Description: "RedactStudio"; Types: full compact custom; Flags: fixed
Name: "captions"; Description: "Captions and speech tools (about 1.5 GB)"; Types: full custom
#ifdef Cuda
Name: "captions\nvidia"; Description: "Faster captions on NVIDIA graphics (about 2 GB)"; Types: custom; Flags: dontinheritcheck
#endif
#endif

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "contextmenu"; Description: "Add 'Redact with RedactStudio' to the right-click menu for photos and videos"; Flags: unchecked
Name: "openwith"; Description: "Register RedactStudio in 'Open with' for photos and videos"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#ifdef Captions
; The speech model, in the folder the app reads it from (_internal\models\whisper-medium); local files only. Only the
; model's own files (tools\fetch_models.py checks them): never a download cache
Source: "{#Captions}\*"; Excludes: ".cache,.gitattributes,*.part"; DestDir: "{app}\_internal\models\whisper-medium"; Components: captions; Flags: ignoreversion recursesubdirs
#ifdef Cuda
; NVIDIA's CUDA libraries for the speech model (cuBLAS, cuDNN, NVRTC) and their licence texts
Source: "{#Cuda}\*"; DestDir: "{app}\_internal\cuda"; Components: captions\nvidia; Flags: ignoreversion recursesubdirs
#endif
#endif
Source: "{#Root}\README.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Root}\THIRD-PARTY-NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Root}\build\installer\installed.flag"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

; HKA = the current user's registry for a per-user install, the machine's for an all-users install.
[Registry]
; "Redact with RedactStudio" in the right-click menu of photos and videos (only with the task chosen)
#define ContextMenu(Ext) \
  "Root: HKA; Subkey: ""Software\Classes\SystemFileAssociations\" + Ext + "\shell\RedactStudio""; ValueType: string; ValueName: """"; ValueData: ""Redact with RedactStudio""; Tasks: contextmenu; Flags: uninsdeletekey" + NewLine + \
  "Root: HKA; Subkey: ""Software\Classes\SystemFileAssociations\" + Ext + "\shell\RedactStudio""; ValueType: string; ValueName: ""Icon""; ValueData: """"""{app}\" + AppExe + """"",0""; Tasks: contextmenu" + NewLine + \
  "Root: HKA; Subkey: ""Software\Classes\SystemFileAssociations\" + Ext + "\shell\RedactStudio\command""; ValueType: string; ValueName: """"; ValueData: """"""{app}\" + AppExe + """"" """"%1""""""; Tasks: contextmenu" + NewLine
#emit ContextMenu(".jpg")
#emit ContextMenu(".jpeg")
#emit ContextMenu(".png")
#emit ContextMenu(".bmp")
#emit ContextMenu(".webp")
#emit ContextMenu(".mp4")
#emit ContextMenu(".mov")
#emit ContextMenu(".avi")
#emit ContextMenu(".mkv")
#emit ContextMenu(".m4v")
#emit ContextMenu(".heic")
#emit ContextMenu(".heif")
#emit ContextMenu(".hif")
; "Open with" for photos and videos (only with the task chosen): an application entry and a ProgID listed for each type
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"; Tasks: openwith; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\RedactStudio.Media"; ValueType: string; ValueName: ""; ValueData: "Photo or video (RedactStudio)"; Tasks: openwith; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\RedactStudio.Media\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"",0"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\RedactStudio.Media\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: openwith
#define OpenWith(Ext) \
  "Root: HKA; Subkey: ""Software\Classes\Applications\" + AppExe + "\SupportedTypes""; ValueType: string; ValueName: """ + Ext + """; ValueData: """"; Tasks: openwith" + NewLine + \
  "Root: HKA; Subkey: ""Software\Classes\" + Ext + "\OpenWithProgids""; ValueType: none; ValueName: ""RedactStudio.Media""; Tasks: openwith; Flags: uninsdeletevalue" + NewLine
#emit OpenWith(".jpg")
#emit OpenWith(".jpeg")
#emit OpenWith(".png")
#emit OpenWith(".bmp")
#emit OpenWith(".webp")
#emit OpenWith(".mp4")
#emit OpenWith(".mov")
#emit OpenWith(".avi")
#emit OpenWith(".mkv")
#emit OpenWith(".m4v")
#emit OpenWith(".heic")
#emit OpenWith(".heif")
#emit OpenWith(".hif")

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start RedactStudio"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Always: files the app made in its own folder and the settings (settings.json, window.ini). The saved photos and
; videos only when "Also delete my saved photos and videos" is ticked ([Code] below).
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{userappdata}\RedactStudio"
; Proxies (encrypted, normally deleted when the app closes; studio/paths.py PROXY_DIR)
Type: filesandordirs; Name: "{localappdata}\RedactStudio"

[Code]
var
  DeleteMedia: Boolean;

#ifdef Cuda
{ "Faster captions on NVIDIA graphics" is ticked only when Windows has an NVIDIA driver (its nvcuda.dll). }
procedure InitializeWizard();
begin
  if FileExists(ExpandConstant('{sys}\nvcuda.dll')) then
    WizardSelectComponents('captions\nvidia');
end;
#endif

function ExpandEnvironmentStrings(lpSrc: String; lpDst: String; nSize: DWORD): DWORD;
  external 'ExpandEnvironmentStringsW@kernel32.dll stdcall';

function Expanded(const Value: String): String;
var
  Buf: String;
  N: DWORD;
begin
  SetLength(Buf, 2048);
  N := ExpandEnvironmentStrings(Value, Buf, 2048);
  if (N > 0) and (N <= 2048) then
    Result := Copy(Buf, 1, N - 1)
  else
    Result := Value;
end;

{ A full folder path: C:\... or \\server\share\..., nothing left unexpanded (%), no ".." }
function IsFullPath(const P: String): Boolean;
begin
  Result := (Length(P) >= 3) and (Pos('%', P) = 0) and (Pos('..', P) = 0) and
    (((P[2] = ':') and (P[3] = '\')) or (Copy(P, 1, 2) = '\\'));
end;

{ The user's Pictures / Videos folder, where Windows keeps it (moved or in OneDrive): the same place the app finds
  with SHGetKnownFolderPath, which reads these values. An empty or broken value falls back to the profile's folder;
  '' if even that is not a full path (then nothing is ever deleted). }
function ShellFolder(const Name, Fallback: String): String;
var
  Value: String;
begin
  Result := '';
  if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders', Name, Value) then
    Result := RemoveBackslashUnlessRoot(Expanded(Value));
  if not IsFullPath(Result) then
    Result := RemoveBackslashUnlessRoot(ExpandConstant('{%USERPROFILE}')) + '\' + Fallback;
  if not IsFullPath(Result) then
    Result := '';
end;

function LibraryFolder(const Name, Fallback: String): String;
var
  Base: String;
begin
  Base := ShellFolder(Name, Fallback);
  if Base = '' then
    Result := ''
  else
    Result := Base + '\RedactStudio';
end;

function PhotosLibrary(): String;
begin
  Result := LibraryFolder('My Pictures', 'Pictures');
end;

function VideosLibrary(): String;
begin
  Result := LibraryFolder('My Video', 'Videos');
end;

function GetFileAttributes(lpFileName: String): DWORD;
  external 'GetFileAttributesW@kernel32.dll stdcall';

{ A link or junction (FILE_ATTRIBUTE_REPARSE_POINT): never followed by a delete }
function IsLink(const P: String): Boolean;
var
  A: DWORD;
begin
  A := GetFileAttributes(P);
  Result := (A <> $FFFFFFFF) and ((A and $400) <> 0);
end;

{ Shown on the uninstaller's first screen }
function Shown(const P: String): String;
begin
  if P = '' then
    Result := '(folder not found: nothing will be deleted)'
  else
    Result := P;
end;

{ Deleted only if it is <an existing folder that is not a drive root>\RedactStudio: a broken path can never reach
  the root of a drive or anything else. }
function SafeToDelete(const P: String): Boolean;
var
  Parent: String;
begin
  Parent := ExtractFileDir(P);
  Result := IsFullPath(P) and (CompareText(ExtractFileName(P), 'RedactStudio') = 0) and
    (Parent <> '') and (RemoveBackslashUnlessRoot(Parent) <> RemoveBackslashUnlessRoot(ExtractFileDrive(P) + '\')) and
    (Length(Parent) > 3) and DirExists(Parent) and DirExists(P) and not IsLink(P);
end;

{ First screen of the uninstaller: what is removed, and the UNTICKED choice to delete the saved photos and videos.
  A silent uninstall never deletes them. }
function InitializeUninstall(): Boolean;
var
  Form: TSetupForm;
  Note: TNewStaticText;
  Box: TNewCheckBox;
  OkButton, CancelButton: TNewButton;
begin
  DeleteMedia := False;
  Result := True;
  if UninstallSilent() then
    Exit;
  Form := CreateCustomForm(ScaleX(480), ScaleY(210), False, False);
  try
    Form.Caption := 'Uninstall RedactStudio';
    Note := TNewStaticText.Create(Form);
    Note.Parent := Form;
    Note.AutoSize := False;
    Note.WordWrap := True;
    Note.Left := ScaleX(20);
    Note.Top := ScaleY(18);
    Note.Width := Form.ClientWidth - ScaleX(40);
    Note.Height := ScaleY(96);
    Note.Caption := 'RedactStudio and its settings will be removed.' + #13#10 + #13#10 +
      'Your saved photos and videos are kept:' + #13#10 + '    ' + Shown(PhotosLibrary()) + #13#10 + '    ' + Shown(VideosLibrary());
    Box := TNewCheckBox.Create(Form);
    Box.Parent := Form;
    Box.Left := ScaleX(20);
    Box.Top := ScaleY(124);
    Box.Width := Form.ClientWidth - ScaleX(40);
    Box.Height := ScaleY(22);
    Box.Caption := 'Also delete my saved photos and videos';
    Box.Checked := False;
    CancelButton := TNewButton.Create(Form);
    CancelButton.Parent := Form;
    CancelButton.Caption := 'Cancel';
    CancelButton.ModalResult := mrCancel;
    CancelButton.Cancel := True;
    CancelButton.Width := ScaleX(96);
    CancelButton.Height := ScaleY(28);
    CancelButton.Left := Form.ClientWidth - ScaleX(20) - CancelButton.Width;
    CancelButton.Top := Form.ClientHeight - ScaleY(18) - CancelButton.Height;
    OkButton := TNewButton.Create(Form);
    OkButton.Parent := Form;
    OkButton.Caption := 'Uninstall';
    OkButton.ModalResult := mrOk;
    OkButton.Default := True;
    OkButton.Width := ScaleX(96);
    OkButton.Height := ScaleY(28);
    OkButton.Left := CancelButton.Left - ScaleX(10) - OkButton.Width;
    OkButton.Top := CancelButton.Top;
    Form.ActiveControl := OkButton;
    Result := Form.ShowModal() = mrOk;
    DeleteMedia := Result and Box.Checked;
  finally
    Form.Free();
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and DeleteMedia then
  begin
    if SafeToDelete(PhotosLibrary()) then
      DelTree(PhotosLibrary(), True, True, True);
    if SafeToDelete(VideosLibrary()) then
      DelTree(VideosLibrary(), True, True, True);
  end;
end;

#ifdef DumpPreprocessed
  #expr SaveToFile(DumpPreprocessed)
#endif
