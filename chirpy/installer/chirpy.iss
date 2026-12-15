; Chirpy-Setup.exe: the normal Windows installer for Chirpy (Inno Setup 6). Unsigned. Build it with tools/build_chirpy_setup.ps1.
;
; What it does, for the person double-clicking it:
;   - installs for this user only (no administrator), into %LOCALAPPDATA%\Programs\Chirpy unless they choose another folder;
;   - adds "Chirpy" and "Chirpy Read Me" to the Start menu; an optional, unchecked "Start Chirpy when I sign in"; starts Chirpy at the end;
;   - refuses, installing nothing, while the everyday VoiceTool runs (both can't listen for keys at once);
;   - carries words, fixes, history and settings over from an earlier VoiceTool Light install, with setup.ps1's own
;     carry-over code (setup.ps1 -CarryOverOnly): copy, never overwrite, leave the earlier folder alone, say what stayed behind;
;   - puts Chirpy in Windows' Apps list; its uninstaller removes only Chirpy's program files and asks whether to keep the
;     person's words, fixes, history and settings (Yes is the default).
; Command line (silent installs and tests): /VERYSILENT /SUPPRESSMSGBOXES /DIR="..." /TASKS="startatsignin" /NOLAUNCH
;   /FROM="<earlier VoiceTool Light folder>"; the uninstaller takes /VERYSILENT /SUPPRESSMSGBOXES and /DELETEDATA or /KEEPDATA.
#ifndef PackageDir
  #error Pass /DPackageDir=<the built package folder, the one that holds Setup.cmd>; tools/build_chirpy_setup.ps1 does.
#endif
#ifndef ChirpyVersion
  #define ChirpyVersion "1.1.2"
#endif
#ifndef ChirpyBuild
  #define ChirpyBuild "unknown"
#endif
#ifndef NumericVersion
  #define NumericVersion "1.1.2.0"
#endif
#ifndef ImagesDir
  #error Pass /DImagesDir=<folder with the wizard pictures>; tools/build_chirpy_setup.ps1 does.
#endif
#ifndef OutDir
  #define OutDir "."
#endif

[Setup]
AppId={{1B49448A-3E6E-474E-AF3D-07B9227A08A9}
AppName=Chirpy
AppVersion={#ChirpyVersion}
AppVerName=Chirpy {#ChirpyVersion}
AppPublisher=Chirpy
DefaultDirName={localappdata}\Programs\Chirpy
; the license page (MIT, Chirpy's own code): shown as the first wizard page; its text is also installed as LICENSE.txt
LicenseFile={#PackageDir}\LICENSE.txt
DisableProgramGroupPage=yes
DirExistsWarning=no
; (Inno would otherwise re-tick the earlier run's tasks on a silent reinstall, so an unticked sign-in box or /TASKS="" could never be told from the old choice; the wizard re-ticks it itself when the entry exists)
UsePreviousTasks=no
PrivilegesRequired=lowest
; overwrite on upgrade so older releases' broad UninstallDelete rules are never inherited into unins000.dat
UninstallLogMode=overwrite
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutDir}
OutputBaseFilename=Chirpy-Setup
SetupIconFile={#PackageDir}\app\voicetool.ico
UninstallDisplayIcon={app}\voicetool.ico
UninstallDisplayName=Chirpy
WizardStyle=modern
WizardImageFile={#ImagesDir}\wizard-large.bmp,{#ImagesDir}\wizard-large-2x.bmp
WizardSmallImageFile={#ImagesDir}\wizard-small.bmp,{#ImagesDir}\wizard-small-2x.bmp
Compression=lzma2/normal
SolidCompression=yes
SetupMutex=Chirpy-Setup-is-running
CloseApplications=no
RestartApplications=no
VersionInfoVersion={#NumericVersion}
VersionInfoCompany=Chirpy
VersionInfoProductName=Chirpy
VersionInfoDescription=Chirpy setup
VersionInfoTextVersion={#ChirpyVersion} ({#ChirpyBuild})
VersionInfoProductTextVersion={#ChirpyVersion} ({#ChirpyBuild})

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
; (the stock finish-page line says the app "may be launched by selecting the installed shortcuts", right above a ticked "Start Chirpy now")
FinishedLabel=Setup has finished installing [name] on your computer.

[Tasks]
Name: "startatsignin"; Description: "Start Chirpy when I sign in"; Flags: unchecked

[Files]
; the carry-over code, run from setup.ps1 itself (it is extracted to a temporary folder, never installed)
Source: "{#PackageDir}\setup.ps1"; Flags: dontcopy
; the app (its own settings file is only put down when there is none: a carried-over or earlier one stays, and stays at uninstall)
Source: "{#PackageDir}\app\*"; DestDir: "{app}"; Excludes: "config.json,__pycache__"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#PackageDir}\app\config.json"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#PackageDir}\python\*"; DestDir: "{app}\python"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#PackageDir}\models\*"; DestDir: "{app}\models"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#PackageDir}\LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PackageDir}\THIRD-PARTY-NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PackageDir}\README.txt"; DestDir: "{app}"; Flags: ignoreversion
; the file that marks a folder as Chirpy's (version inside); it stays after an uninstall that keeps the person's own files,
; so installing again into that folder is allowed and finds them
Source: "{#PackageDir}\VERSION.txt"; DestDir: "{app}"; DestName: ".voicetool-light-from-daily"; Flags: ignoreversion uninsneveruninstall

[InstallDelete]
; an earlier Setup.cmd install's own uninstaller & inventory: Windows' Apps list has this one's now
Type: files; Name: "{app}\uninstall.ps1"
Type: files; Name: "{app}\Uninstall Chirpy.cmd"
Type: files; Name: "{app}\.chirpy-owned.tsv"

[Icons]
Name: "{autoprograms}\Chirpy"; Filename: "{app}\python\pythonw.exe"; Parameters: "-s -E ""{app}\voicetool.py"" --settings"; WorkingDir: "{app}"; IconFilename: "{app}\voicetool.ico"; Comment: "Chirpy: talk anywhere and it types. Opens the Chirpy window."
Name: "{autoprograms}\Chirpy Read Me"; Filename: "{app}\README.txt"; Comment: "What Chirpy does, how to use it and what stays on your PC."

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-s -E ""{app}\voicetool.py"" --settings"; WorkingDir: "{app}"; Description: "Start Chirpy now"; Flags: nowait postinstall skipifsilent

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';
  OldRunName = 'VoiceTool Light';
  Marker = '.voicetool-light-from-daily';
  EverydayText = 'Your everyday VoiceTool is running.' + #13#10 + 'Quit it first (right-click its microphone icon by the clock,' + #13#10 +
    'then choose Quit VoiceTool), then run Setup again.' + #13#10 + 'Nothing was installed.';

var
  CarryPage: TOutputMsgMemoWizardPage;
  CarryNotes: TArrayOfString;
  CarriedSignIn: Boolean;
  SignInPreset: Boolean;
  DeleteData: Boolean;
  UninstallPreFailures: TArrayOfString;

function ChirpyOpenMutex(Access: Cardinal; Inherit: Integer; Name: String): THandle;
  external 'OpenMutexW@kernel32.dll stdcall';
function ChirpyCloseHandle(Handle: THandle): Integer;
  external 'CloseHandle@kernel32.dll stdcall';
function ChirpySetEnvW(Name, Value: String): Integer;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';
function ChirpyGetFileAttributesW(Path: String): Cardinal;
  external 'GetFileAttributesW@kernel32.dll stdcall';
function ChirpyCreateFileW(lpFileName: String; dwDesiredAccess, dwShareMode: Cardinal;
  lpSecurityAttributes: Integer; dwCreationDisposition, dwFlagsAndAttributes: Cardinal; hTemplateFile: THandle): THandle;
  external 'CreateFileW@kernel32.dll stdcall';

function HasSwitch(Name: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), Name) = 0 then
      Result := True;
end;

procedure ChirpySetEnv(Name, Value: String);
begin
  ChirpySetEnvW(Name, Value);
end;

// Did the command line name its tasks at all (/TASKS=..., even an empty list)? ExpandConstant's {param:} can't tell an empty
// list from no switch.
function TasksNamed: Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(Copy(ParamStr(I), 1, 7), '/TASKS=') = 0 then
      Result := True;
end;

// Is "Start Chirpy when I sign in" ticked? In the wizard: the box. In a silent install: only when /TASKS= lists it. (Inno's own
// WizardIsTaskSelected says "ticked" in a silent reinstall even for /TASKS="" or no /TASKS, so it can't be used there; found
// by the Sandbox.)
function SignInTicked: Boolean;
begin
  if WizardSilent then
    Result := TasksNamed and (Pos(',startatsignin,', ',' + Lowercase(ExpandConstant('{param:TASKS|}')) + ',') > 0)
  else
    Result := WizardIsTaskSelected('startatsignin');
end;

function Quoted(Text: String): String;
begin
  Result := '"' + Text + '"';
end;

// One command-line argument for a program started without a shell: in quotes, and a trailing backslash (a drive root such as
// D:\) doubled so it can't swallow the closing quote. Windows file names can't hold a quote, so nothing else needs escaping.
function Arg(Text: String): String;
begin
  if (Text <> '') and (Text[Length(Text)] = '\') then
    Text := Text + '\';
  Result := '"' + Text + '"';
end;

// The everyday VoiceTool holds this name while it runs (setup.ps1 looks for the same one).
function EverydayVoiceToolRunning: Boolean;
var
  Handle: THandle;
begin
  Handle := ChirpyOpenMutex($00100000, 0, 'VoiceTool-single-instance');  // SYNCHRONIZE
  Result := Handle <> 0;
  if Result then
    ChirpyCloseHandle(Handle);
end;

function InitializeSetup: Boolean;
begin
  Result := True;
  if EverydayVoiceToolRunning then
  begin
    Log(EverydayText);
    SuppressibleMsgBox(EverydayText, mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

function FolderHasFiles(Dir: String): Boolean;
var
  Found: TFindRec;
begin
  Result := False;
  if FindFirst(Dir + '\*', Found) then
  try
    repeat
      if (Found.Name <> '.') and (Found.Name <> '..') then
      begin
        Result := True;
        Break;
      end;
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

// A new folder, an empty one, or one Chirpy was installed in: never a folder that already holds someone else's files.
function FolderIsFine(Dir: String): Boolean;
begin
  Result := (not DirExists(Dir)) or (not FolderHasFiles(Dir)) or FileExists(Dir + '\' + Marker);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectDir then
    if not FolderIsFine(RemoveBackslash(WizardDirValue)) then
    begin
      SuppressibleMsgBox(RemoveBackslash(WizardDirValue) + ' already has other files in it. Choose an empty folder or a folder Chirpy was installed in.', mbError, MB_OK, IDOK);
      Result := False;
    end;
end;

// Runs setup.ps1 in one of its installer modes (CarryOverOnly, RetireOnly, FindChirpy). Returns its exit code; what it printed
// is in Said, what it wrote to -ResultFile in Lines.
function RunSetupScript(Mode, Extra: String; var Said, Lines: TArrayOfString): Integer;
var
  Script, OutFile, ResultFile: String;
  Code: Integer;
begin
  ExtractTemporaryFile('setup.ps1');
  Script := ExpandConstant('{tmp}\setup.ps1');
  OutFile := ExpandConstant('{tmp}\setup-script-out.txt');
  ResultFile := ExpandConstant('{tmp}\setup-script-result.txt');
  DeleteFile(OutFile);
  DeleteFile(ResultFile);
  SetArrayLength(Said, 0);
  SetArrayLength(Lines, 0);
  // powershell.exe is started directly (never through cmd.exe, which would expand %NAME% inside a folder name): its own words
  // come back through -SaidFile instead of a redirection
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -ExecutionPolicy Bypass -File ' + Arg(Script) + ' ' + Mode + ' -ResultFile ' + Arg(ResultFile) +
      ' -SaidFile ' + Arg(OutFile) + Extra, '', SW_HIDE, ewWaitUntilTerminated, Code) then
    Code := -1;
  LoadStringsFromFile(OutFile, Said);
  LoadStringsFromFile(ResultFile, Lines);
  Result := Code;
end;

// A Chirpy installed by Setup.cmd (or by this installer) somewhere other than the usual folder: its Start menu or sign-in entry
// names it. Unless the person gave /DIR= or this installer already knows the folder, it is the folder offered, so Setup updates
// it in place instead of making a second Chirpy beside it.
procedure UseExistingChirpyFolder;
var
  Code, At: Integer;
  Dir: String;
  Lines, Said: TArrayOfString;
begin
  if ExpandConstant('{param:DIR|}') <> '' then
    Exit;
  if RegValueExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{1B49448A-3E6E-474E-AF3D-07B9227A08A9}_is1', 'Inno Setup: App Path') then
    Exit;
  Code := RunSetupScript('-FindChirpy', '', Said, Lines);
  if (Code = 0) and (GetArrayLength(Lines) > 0) then
  begin
    Dir := Trim(Lines[0]);
    At := Pos(':\', Dir);
    if At > 1 then
      Dir := Copy(Dir, At - 1, Length(Dir));  // (a byte-order mark in front of the drive letter is dropped)
    if (Dir <> '') and DirExists(Dir) and FileExists(Dir + '\' + Marker) then
    begin
      Log('An existing Chirpy was found in ' + Dir + ': it is updated in place.');
      WizardForm.DirEdit.Text := Dir;
    end;
  end;
end;

procedure InitializeWizard;
begin
  UseExistingChirpyFolder;
  CarryPage := CreateOutputMsgMemoPage(wpInstalling, 'Your earlier install', 'What Chirpy did with VoiceTool Light',
    'Setup found an earlier VoiceTool Light install:', '');
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = CarryPage.ID) and (GetArrayLength(CarryNotes) = 0);
end;

procedure CurPageChanged(CurPageID: Integer);
var
  I: Integer;
  Text: String;
begin
  // somebody who started VoiceTool Light at sign-in gets the same for Chirpy (they can untick it)
  if (CurPageID = wpSelectTasks) and (not SignInPreset) then
  begin
    SignInPreset := True;
    if RegValueExists(HKCU, RunKey, OldRunName) or RegValueExists(HKCU, RunKey, 'Chirpy') then
      WizardSelectTasks('startatsignin');
  end;
  if CurPageID = CarryPage.ID then
  begin
    Text := '';
    for I := 0 to GetArrayLength(CarryNotes) - 1 do
      Text := Text + CarryNotes[I] + #13#10 + #13#10;
    CarryPage.RichEditViewer.Lines.Text := Text;
  end;
end;

// Runs setup.ps1 -CarryOverOnly before any file is put down: the same checks, the same stopping of a copy that is running, and
// the same carry-over as Setup.cmd (nothing is copied by it; it marks the folder as Chirpy's, so a canceled or failed install
// leaves a folder Setup accepts again). A refusal comes back as plain words and stops the install before it begins.
procedure RunCarryOver;
var
  From, Extra, Text: String;
  Code, I: Integer;
  Lines, Said: TArrayOfString;
begin
  From := ExpandConstant('{param:From|}');
  Extra := ' -InstallDir ' + Arg(RemoveBackslash(WizardDirValue));
  if From <> '' then
    Extra := Extra + ' -From ' + Arg(From);
  Code := RunSetupScript('-CarryOverOnly', Extra, Said, Lines);
  if Code <> 0 then
  begin
    Text := '';
    for I := 0 to GetArrayLength(Said) - 1 do
      if Trim(Said[I]) <> '' then
        Text := Text + Said[I] + #13#10;
    if Text = '' then
      Text := 'Setup could not get the install folder ready. Nothing was installed.';
    Log('Carry-over step failed (' + IntToStr(Code) + '): ' + Text);
    SuppressibleMsgBox(Text, mbError, MB_OK, IDOK);
    Abort;
  end;
  SetArrayLength(CarryNotes, 0);
  for I := 1 to GetArrayLength(Lines) - 1 do
    if Trim(Lines[I]) <> '' then
    begin
      SetArrayLength(CarryNotes, GetArrayLength(CarryNotes) + 1);
      CarryNotes[GetArrayLength(CarryNotes) - 1] := Lines[I];
      Log('Carry-over: ' + Lines[I]);
    end;
end;

// After the install has worked (never before: a canceled or failed install leaves the earlier VoiceTool Light exactly as it
// was): its Start menu entry and sign-in entry give way to Chirpy's. A sign-in entry it had becomes Chirpy's, unless the person
// unticked the box.
procedure RunRetire;
var
  Code: Integer;
  Lines, Said: TArrayOfString;
begin
  CarriedSignIn := False;
  Code := RunSetupScript('-RetireOnly', ' -InstallDir ' + Arg(RemoveBackslash(WizardDirValue)), Said, Lines);
  if Code <> 0 then
    Log('Taking away the earlier VoiceTool Light entries did not finish (' + IntToStr(Code) + '); the new install is complete.')
  else if (GetArrayLength(Lines) > 0) and (Pos('signin=1', Lines[0]) > 0) then
    CarriedSignIn := True;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
  PythonwPath, Script, RunValue: String;
begin
  if CurStep = ssInstall then
    RunCarryOver;
  if CurStep = ssPostInstall then
  begin
    RunRetire;
    PythonwPath := ExpandConstant('{app}\python\pythonw.exe');
    Script := ExpandConstant('{app}\voicetool.py');
    Log('Sign-in entry: silent=' + IntToStr(Ord(WizardSilent)) + ', ticked=' + IntToStr(Ord(SignInTicked)) + ', carried=' + IntToStr(Ord(CarriedSignIn)) + ', tasks named=' + IntToStr(Ord(TasksNamed)) + ', entry present=' + IntToStr(Ord(RegValueExists(HKCU, RunKey, 'Chirpy'))));
    // What the person chose wins over what the earlier install did: the wizard's box, or a silent install's /TASKS= (even an
    // empty one). Only a silent install that names no tasks at all keeps the earlier VoiceTool Light's sign-in entry.
    if SignInTicked or (WizardSilent and (not TasksNamed) and CarriedSignIn) then
      RegWriteStringValue(HKCU, RunKey, 'Chirpy', Quoted(PythonwPath) + ' -s -E ' + Quoted(Script))
    else if ((not WizardSilent) or TasksNamed) and RegQueryStringValue(HKCU, RunKey, 'Chirpy', RunValue) then
      // unticked on a reinstall (in the wizard, or a silent one that names its tasks with /TASKS=): the entry an earlier install
      // of this folder made goes (another folder's entry stays). A silent install that names no tasks leaves it as it is.
      if Pos(Lowercase(RemoveBackslash(ExpandConstant('{app}')) + '\'), Lowercase(RunValue)) > 0 then
        RegDeleteValue(HKCU, RunKey, 'Chirpy');
    // a silent install starts it too, like Setup.cmd does (/NOLAUNCH to not); the wizard asks on its last page
    if WizardSilent and (not HasSwitch('/NOLAUNCH')) then
      Exec(PythonwPath, '-s -E ' + Quoted(Script) + ' --settings', ExpandConstant('{app}'), SW_SHOWNORMAL, ewNoWait, Code);
  end;
end;

// ---- uninstall ----

function AskDeleteData: Boolean;
begin
  if HasSwitch('/DELETEDATA') then
    Result := True
  else if HasSwitch('/KEEPDATA') then
    Result := False
  else
    Result := SuppressibleMsgBox('Chirpy is being removed from ' + ExpandConstant('{app}') + '.' + #13#10 + #13#10 +
      'Keep your words, fixes, history and settings?' + #13#10 + #13#10 +
      'Yes keeps them in that folder, so installing Chirpy again finds them.' + #13#10 +
      'No deletes them.', mbConfirmation, MB_YESNO or MB_DEFBUTTON1, IDYES) = IDNO;
end;

function AllDigits(S: String; MinLen, MaxLen: Integer): Boolean;
var
  I: Integer;
begin
  Result := (Length(S) >= MinLen) and (Length(S) <= MaxLen);
  for I := 1 to Length(S) do
    if (S[I] < '0') or (S[I] > '9') then
      Result := False;
end;

function IsHex8(S: String): Boolean;
var
  I: Integer;
begin
  Result := Length(S) = 8;
  for I := 1 to Length(S) do
    if not (((S[I] >= '0') and (S[I] <= '9')) or ((S[I] >= 'a') and (S[I] <= 'f'))) then
      Result := False;
end;

// words.txt.<process id>-<8 lowercase hex>.tmp (or corrections.json. / usual_words.json. / config.json.): the temporary file a cut-off save leaves
function IsGeneratedTemp(Name, Prefix: String): Boolean;
var
  Rest: String;
  Dash: Integer;
begin
  Result := False;
  if Length(Name) < Length(Prefix) + 14 then
    Exit;
  if (CompareText(Copy(Name, 1, Length(Prefix)), Prefix) <> 0) or (CompareText(Copy(Name, Length(Name) - 3, 4), '.tmp') <> 0) then
    Exit;
  Rest := Copy(Name, Length(Prefix) + 1, Length(Name) - Length(Prefix) - 4);
  Dash := Pos('-', Rest);
  Result := (Dash > 1) and (Length(Rest) = Dash + 8) and AllDigits(Copy(Rest, 1, Dash - 1), 1, 10) and IsHex8(Copy(Rest, Dash + 1, 8));
end;

function IsLeapYear(Year: Integer): Boolean;
begin
  Result := ((Year mod 4 = 0) and (Year mod 100 <> 0)) or (Year mod 400 = 0);
end;

function DaysInMonth(Year, Month: Integer): Integer;
begin
  case Month of
    2: if IsLeapYear(Year) then Result := 29 else Result := 28;
    4, 6, 9, 11: Result := 30;
  else
    Result := 31;
  end;
end;

// <stem>.<kind>-<yyyymmdd>-<hhmmss>[-<n>].<ext>: the copy of an unreadable or reset file Chirpy keeps (light_files.py / light_keys.py).
// Exact calendar date (month lengths, leap years) and time, and a suffix only from 2 to 99 (no leading zero), never a user's own look-alike.
function IsGeneratedCopy(Name, Prefix, Ext: String): Boolean;
var
  Rest: String;
  Suffix, Year, Month, Day: Integer;
begin
  Result := False;
  if Length(Name) < Length(Prefix) + Length(Ext) + 15 then
    Exit;
  if (CompareText(Copy(Name, 1, Length(Prefix)), Prefix) <> 0) or (CompareText(Copy(Name, Length(Name) - Length(Ext) + 1, Length(Ext)), Ext) <> 0) then
    Exit;
  Rest := Copy(Name, Length(Prefix) + 1, Length(Name) - Length(Prefix) - Length(Ext));
  if (Length(Rest) <> 15) and (Length(Rest) <> 17) and (Length(Rest) <> 18) then
    Exit;
  if not (AllDigits(Copy(Rest, 1, 8), 8, 8) and (Rest[9] = '-') and AllDigits(Copy(Rest, 10, 6), 6, 6)) then
    Exit;
  Year := StrToIntDef(Copy(Rest, 1, 4), 0);
  Month := StrToIntDef(Copy(Rest, 5, 2), 0);
  Day := StrToIntDef(Copy(Rest, 7, 2), 0);
  if not ((Year >= 1) and (Month >= 1) and (Month <= 12) and
          (Day >= 1) and (Day <= DaysInMonth(Year, Month)) and
          (StrToIntDef(Copy(Rest, 10, 2), 99) <= 23) and (StrToIntDef(Copy(Rest, 12, 2), 99) <= 59) and
          (StrToIntDef(Copy(Rest, 14, 2), 99) <= 59)) then
    Exit;
  if Length(Rest) = 15 then
  begin
    Result := True;
    Exit;
  end;
  Suffix := StrToIntDef(Copy(Rest, 17, 2), 0);
  Result := (Rest[16] = '-') and AllDigits(Copy(Rest, 17, Length(Rest) - 16), 1, 2) and (Rest[17] <> '0') and (Suffix >= 2) and (Suffix <= 99);
end;

procedure AddFailure(var Failed: TArrayOfString; Name: String);
var
  I, N: Integer;
begin
  for I := 0 to GetArrayLength(Failed) - 1 do
    if CompareText(Failed[I], Name) = 0 then
      Exit;
  N := GetArrayLength(Failed);
  SetArrayLength(Failed, N + 1);
  Failed[N] := Name;
end;

function IsNotReparsePoint(Path: String): Boolean;
var
  Attrs: Cardinal;
begin
  Attrs := ChirpyGetFileAttributesW(Path);
  Result := (Attrs <> $FFFFFFFF) and ((Attrs and $0400) = 0);
end;

function IsOwnedSoundFile(Name: String): Boolean;
var
  Stem, Part: String;
  P, Dash: Integer;
begin
  Result := False;
  if (Length(Name) < 9) or (CompareText(Copy(Name, Length(Name) - 3, 4), '.wav') <> 0) then
    Exit;
  Stem := Copy(Name, 1, Length(Name) - 4);
  P := Pos('_v', Stem);
  if (P <= 3) or not AllDigits(Copy(Stem, P + 2, Length(Stem) - P - 1), 1, 6) then
    Exit;
  Stem := Copy(Stem, 1, P - 1);
  while Stem <> '' do
  begin
    P := Pos('_', Stem);
    if P > 0 then
    begin
      Part := Copy(Stem, 1, P - 1);
      Stem := Copy(Stem, P + 1, Length(Stem));
      if Stem = '' then Exit;
    end
    else
    begin
      Part := Stem;
      Stem := '';
    end;
    Dash := Pos('-', Part);
    if (Dash <= 1) or (Dash >= Length(Part)) then Exit;
    if not (AllDigits(Copy(Part, 1, Dash - 1), 1, 6) and AllDigits(Copy(Part, Dash + 1, Length(Part) - Dash), 1, 6)) then
      Exit;
  end;
  Result := True;
end;

#ifdef PycManifest
  #include PycManifest
#else
  #include AddBackslash(PackageDir) + "..\chirpy-owned-pyc.iss"
#endif

function HasLowerSuffix(Low, Suffix: String): Boolean;
begin
  Result := (Length(Low) > Length(Suffix)) and
            (Copy(Low, Length(Low) - Length(Suffix) + 1, Length(Suffix)) = Suffix);
end;

function ExtractCpython313ModName(Name: String; var ModName: String): Boolean;
var
  Low: String;
begin
  Result := False;
  Low := Lowercase(Name);
  if HasLowerSuffix(Low, '.cpython-313.pyc') then
    ModName := Copy(Low, 1, Length(Low) - 16)
  else if HasLowerSuffix(Low, '.cpython-313.opt-1.pyc') then
    ModName := Copy(Low, 1, Length(Low) - 22)
  else if HasLowerSuffix(Low, '.cpython-313.opt-2.pyc') then
    ModName := Copy(Low, 1, Length(Low) - 22)
  else
    Exit;
  Result := (ModName <> '') and (Pos('.cpython-', ModName) = 0);
end;

function IsBuildOwnedPycFile(RelCacheDir, Name: String): Boolean;
var
  ModName: String;
begin
  Result := ExtractCpython313ModName(Name, ModName) and IsBuildOwnedPycModule(Lowercase(RelCacheDir), ModName);
end;

function IsOwnedPycacheFile(Name: String): Boolean;
begin
  Result := IsBuildOwnedPycFile('__pycache__', Name);
end;

function TryDeleteOwnedFile(Dir, Name: String; var Failed: TArrayOfString): Boolean;
var
  FullPath: String;
begin
  FullPath := Dir + '\' + Name;
  if not FileExists(FullPath) then
  begin
    Result := True;
    Exit;
  end;
  if not IsNotReparsePoint(FullPath) then
  begin
    Log('Skipped redirect when removing ' + FullPath);
    AddFailure(Failed, Name);
    Result := False;
    Exit;
  end;
  DeleteFile(FullPath);
  if FileExists(FullPath) then
  begin
    Log('Could not remove owned item: ' + FullPath);
    AddFailure(Failed, Name);
    Result := False;
  end
  else
  begin
    Log('Removed owned item: ' + Name);
    Result := True;
  end;
end;

procedure CleanOwnedSounds(var Failed: TArrayOfString);
var
  TempDir, SoundsDir: String;
  Found: TFindRec;
begin
  TempDir := RemoveBackslash(ExpandConstant('{%TEMP}'));
  if TempDir = '' then
    Exit;
  SoundsDir := TempDir + '\voicetool-light-sounds';
  if not DirExists(SoundsDir) then
    Exit;
  if not IsNotReparsePoint(SoundsDir) then
  begin
    Log('Skipped redirect ' + SoundsDir);
    AddFailure(Failed, 'voicetool-light-sounds');
    Exit;
  end;
  if FindFirst(SoundsDir + '\*', Found) then
  try
    repeat
      if ((Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0) and ((Found.Attributes and $0400) = 0) then
        if IsOwnedSoundFile(Found.Name) then
          TryDeleteOwnedFile(SoundsDir, Found.Name, Failed);
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
  RemoveDir(SoundsDir);
end;

procedure CleanPycacheFilesInDir(CacheDir, RelCacheDir, ParentDir: String; var Failed: TArrayOfString);
var
  Found: TFindRec;
  ModName: String;
  KeepUserPy: Boolean;
begin
  if not IsBuildOwnedPycDir(Lowercase(RelCacheDir)) then
    Exit;
  if not DirExists(CacheDir) then
    Exit;
  if not IsNotReparsePoint(CacheDir) then
  begin
    Log('Skipped redirect ' + CacheDir);
    AddFailure(Failed, RelCacheDir);
    Exit;
  end;
  if FindFirst(CacheDir + '\*', Found) then
  try
    repeat
      if ((Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0) and ((Found.Attributes and $0400) = 0) then
        if ExtractCpython313ModName(Found.Name, ModName) and IsBuildOwnedPycFile(RelCacheDir, Found.Name) then
        begin
          KeepUserPy := FileExists(ParentDir + '\' + ModName + '.py') or FileExists(ParentDir + '\' + ModName + '.pyw');
          if not KeepUserPy then
            TryDeleteOwnedFile(CacheDir, Found.Name, Failed);
        end;
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
  RemoveDir(CacheDir);
end;

procedure CleanOwnedPycache(Dir: String; var Failed: TArrayOfString);
begin
  CleanPycacheFilesInDir(Dir + '\__pycache__', '__pycache__', Dir, Failed);
end;

procedure CleanOwnedPyTreeRecursive(SubDir, RelDir: String; Depth: Integer; var Failed: TArrayOfString);
var
  Found: TFindRec;
  Child, ChildRel: String;
begin
  if (Depth > 20) or (not DirExists(SubDir)) then
    Exit;
  if not IsNotReparsePoint(SubDir) then
  begin
    Log('Skipped redirect ' + SubDir);
    AddFailure(Failed, SubDir);
    Exit;
  end;
  if FindFirst(SubDir + '\*', Found) then
  try
    repeat
      if (Found.Name <> '.') and (Found.Name <> '..') and ((Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) then
      begin
        Child := SubDir + '\' + Found.Name;
        ChildRel := RelDir + '\' + Found.Name;
        if CompareText(Found.Name, '__pycache__') = 0 then
          CleanPycacheFilesInDir(Child, ChildRel, SubDir, Failed)
        else if IsBuildOwnedPyTreeDir(Lowercase(ChildRel)) then
        begin
          if (Found.Attributes and $0400) <> 0 then
          begin
            Log('Skipped redirect ' + Child);
            AddFailure(Failed, Child);
          end
          else
          begin
            CleanOwnedPyTreeRecursive(Child, ChildRel, Depth + 1, Failed);
            RemoveDir(Child);
          end;
        end;
      end;
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

procedure CleanOwnedRuntimePycache(Dir: String; var Failed: TArrayOfString);
var
  PythonDir: String;
begin
  PythonDir := Dir + '\python';
  if not DirExists(PythonDir) then
    Exit;
  if not IsNotReparsePoint(PythonDir) then
  begin
    Log('Skipped redirect ' + PythonDir);
    AddFailure(Failed, 'python');
    Exit;
  end;
  CleanOwnedPyTreeRecursive(PythonDir, 'python', 0, Failed);
  RemoveDir(PythonDir);
end;

function IsGeneratedDataFile(Name: String): Boolean;
begin
  Result := IsGeneratedTemp(Name, 'words.txt.') or
            IsGeneratedTemp(Name, 'corrections.json.') or
            IsGeneratedTemp(Name, 'usual_words.json.') or
            IsGeneratedTemp(Name, 'config.json.') or
            (CompareText(Name, 'config.json.lock') = 0) or
            IsGeneratedCopy(Name, 'words.damaged-', '.txt') or
            IsGeneratedCopy(Name, 'corrections.damaged-', '.json') or
            IsGeneratedCopy(Name, 'config.damaged-', '.json') or
            IsGeneratedCopy(Name, 'config.reset-', '.json');
end;

procedure DeleteGenerated(Dir: String; var Failed: TArrayOfString);
var
  Found: TFindRec;
begin
  if FindFirst(Dir + '\*', Found) then
  try
    repeat
      if ((Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0) and ((Found.Attributes and $0400) = 0) then
        if IsGeneratedDataFile(Found.Name) then
          TryDeleteOwnedFile(Dir, Found.Name, Failed);
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

function TestOwnedFileUnlocked(Dir, Name: String; var Failed: TArrayOfString): Boolean;
var
  FullPath: String;
  Handle: THandle;
begin
  Result := True;
  FullPath := Dir + '\' + Name;
  if not FileExists(FullPath) then
    Exit;
  if not IsNotReparsePoint(FullPath) then
  begin
    Log('Skipped redirect during lock check: ' + FullPath);
    AddFailure(Failed, Name);
    Result := False;
    Exit;
  end;
  Handle := ChirpyCreateFileW(FullPath, $00010000, 0, 0, 3, $00200080, 0);
  if (Handle = 0) or (Handle = THandle(-1)) then
  begin
    Log('Owned item is in use before uninstall: ' + Name);
    AddFailure(Failed, Name);
    Result := False;
  end
  else
    ChirpyCloseHandle(Handle);
end;

procedure PrecheckOwnedDataLocks(Dir: String; var Failed: TArrayOfString);
var
  Found: TFindRec;
begin
  TestOwnedFileUnlocked(Dir, 'config.json', Failed);
  TestOwnedFileUnlocked(Dir, 'words.txt', Failed);
  TestOwnedFileUnlocked(Dir, 'corrections.json', Failed);
  TestOwnedFileUnlocked(Dir, 'corrections_pending.json', Failed);
  TestOwnedFileUnlocked(Dir, 'history.jsonl', Failed);
  TestOwnedFileUnlocked(Dir, 'usual_words.json', Failed);
  if FindFirst(Dir + '\*', Found) then
  try
    repeat
      if ((Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0) and ((Found.Attributes and $0400) = 0) then
        if IsGeneratedDataFile(Found.Name) then
          TestOwnedFileUnlocked(Dir, Found.Name, Failed);
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

procedure DeleteOwnedDataAndGenerated(Dir: String; var Failed: TArrayOfString);
begin
  TryDeleteOwnedFile(Dir, 'config.json', Failed);
  TryDeleteOwnedFile(Dir, 'words.txt', Failed);
  TryDeleteOwnedFile(Dir, 'corrections.json', Failed);
  TryDeleteOwnedFile(Dir, 'corrections_pending.json', Failed);
  TryDeleteOwnedFile(Dir, 'history.jsonl', Failed);
  TryDeleteOwnedFile(Dir, 'usual_words.json', Failed);
  DeleteGenerated(Dir, Failed);   // (only the copies and temporary files Chirpy's own saves name; never a file the person made)
end;

function OnlyMarkerOrEmpty(Dir, MarkerName: String): Boolean;
var
  Found: TFindRec;
begin
  Result := True;
  if not DirExists(Dir) then
    Exit;
  if FindFirst(Dir + '\*', Found) then
  try
    repeat
      if (Found.Name <> '.') and (Found.Name <> '..') then
        if ((Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) or (CompareText(Found.Name, MarkerName) <> 0) then
        begin
          Result := False;
          Break;
        end;
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

function InitializeUninstall: Boolean;
var
  Dir, PreList: String;
  PreFailed: TArrayOfString;
  I: Integer;
begin
  Result := True;
  Dir := RemoveBackslash(ExpandConstant('{app}'));
  if not IsNotReparsePoint(Dir) then
  begin
    Log('Blocked uninstall on redirect folder ' + Dir);
    if not UninstallSilent then
      SuppressibleMsgBox('Chirpy cannot uninstall because the program folder is a link or redirect: ' + Dir, mbError, MB_OK, IDOK);
    Result := False;
    Exit;
  end;
  if UninstallSilent and HasSwitch('/DELETEDATA') then
  begin
    SetArrayLength(PreFailed, 0);
    PrecheckOwnedDataLocks(Dir, PreFailed);
    if GetArrayLength(PreFailed) > 0 then
    begin
      PreList := '';
      for I := 0 to GetArrayLength(PreFailed) - 1 do
        PreList := PreList + '  - ' + PreFailed[I] + #13#10;
      Log('Aborting silent /DELETEDATA uninstall before commit; locked files: ' + PreList);
      SuppressibleMsgBox('Chirpy could not remove these items from ' + Dir + ':' + #13#10 + #13#10 +
        PreList + #13#10 + 'Close any program using them and remove them yourself if you do not want to keep them.',
        mbError, MB_OK, IDOK);
      Result := False;
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Dir, Value, FailedList, ChoiceText, SilentText, DelSwitchText, KeepSwitchText: String;
  Code, I: Integer;
  Failed: TArrayOfString;
begin
  Dir := RemoveBackslash(ExpandConstant('{app}'));
  if CurUninstallStep = usUninstall then
  begin
    SetArrayLength(UninstallPreFailures, 0);
    // stop only Chirpy instances running from this folder cleanly first, then verify identity & outcome before any fallback
    ChirpySetEnv('CHIRPY_FOLDER', Dir);
    if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -Command "$ErrorActionPreference = ''Stop''; trap { exit 1 }; $here = [IO.Path]::GetFullPath($env:CHIRPY_FOLDER.TrimEnd(''\'')); function Test-IsChirpyCmd([string]$cmd, [string]$norm) { $tokens = New-Object System.Collections.Generic.List[string]; $sb = New-Object System.Text.StringBuilder; $inQ = $false; $hasTok = $false; $i = 0; $n = $cmd.Length; while ($i -lt $n) { $c = $cmd[$i]; if ($c -eq [char]92) { $bs = 0; while ($i -lt $n -and $cmd[$i] -eq [char]92) { $bs++; $i++ }; if ($i -lt $n -and $cmd[$i] -eq [char]34) { $pairs = [int]($bs / 2); if ($pairs -gt 0) { [void]$sb.Append(([string][char]92) * $pairs) }; if (($bs % 2) -eq 1) { [void]$sb.Append([char]34) } else { $inQ = -not $inQ }; $hasTok = $true; $i++ } else { [void]$sb.Append(([string][char]92) * $bs); $hasTok = $true } } elseif ($c -eq [char]34) { $inQ = -not $inQ; $hasTok = $true; $i++ } elseif ((-not $inQ) -and [char]::IsWhiteSpace($c)) { if ($hasTok) { [void]$tokens.Add($sb.ToString()); [void]$sb.Clear(); $hasTok = $false }; $i++ } else { [void]$sb.Append($c); $hasTok = $true; $i++ } }; if ($hasTok) { [void]$tokens.Add($sb.ToString()) }; if ($tokens.Count -lt 2) { return $false }; $scriptArg = $null; $k = 1; while ($k -lt $tokens.Count) { $a = $tokens[$k]; if ($a -eq ''--'') { if (($k + 1) -lt $tokens.Count) { $scriptArg = $tokens[$k + 1] }; break }; if (($a -cmatch ''^-[cm]'') -or ($a -eq ''-'') -or ($a -eq ''-h'') -or ($a -eq ''--help'') -or ($a -eq ''-V'') -or ($a -eq ''--version'')) { return $false }; if (($a -ceq ''-W'') -or ($a -ceq ''-X'') -or ($a -eq ''--check-hash-based-pycs'')) { $k += 2; continue }; if ($a.StartsWith(''-'')) { $k++; continue }; $scriptArg = $a; break }; if (-not $scriptArg) { return $false }; try { if (($scriptArg -notmatch ''^[A-Za-z]:[\\/]'') -and (-not $scriptArg.StartsWith(([string][char]92) + [char]92))) { return $false }; $cand = [IO.Path]::GetFullPath($scriptArg); return (($cand -ieq ($norm + ''\voicetool.py'')) -or ($cand -ieq ($norm + ''\light_start.py''))) } catch { return $false } }; function Get-Chirpy { @(Get-CimInstance Win32_Process | Where-Object { $_.Name -in ''python.exe'',''pythonw.exe'' -and $_.ExecutablePath -and $_.CommandLine -and ([IO.Path]::GetFullPath($_.ExecutablePath) -in ($here + ''\python\python.exe''),($here + ''\python\pythonw.exe'')) -and (Test-IsChirpyCmd ([string]$_.CommandLine) $here) }) }; $matched = @(Get-Chirpy); if (-not $matched.Count) { exit 0 }; $sha = [Security.Cryptography.SHA256]::Create(); try { $hex = ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($here.ToLowerInvariant()))) -replace ''-'', '''').ToLowerInvariant().Substring(0, 16) } finally { $sha.Dispose() }; $evSignaled = $false; $ev = $null; try { if ([Threading.EventWaitHandle]::TryOpenExisting((''Local\Chirpy-Stop-'' + $hex), [ref]$ev)) { try { if ($ev.Set()) { $evSignaled = $true } } finally { $ev.Dispose() } } } catch {}; $closedSent = $false; if (-not $evSignaled) { foreach ($p in $matched) { try { $po = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue; if ($po -and $po.MainWindowHandle -ne [IntPtr]::Zero) { [void]$po.CloseMainWindow() } } catch {} }; $closedSent = $true }; for ($i = 0; $i -lt 80; $i++) { $cur = @(Get-Chirpy); $alive = @($matched | Where-Object { $m = $_; $cur | Where-Object { $_.ProcessId -eq $m.ProcessId -and [string]$_.CreationDate -eq [string]$m.CreationDate } }); if (-not $alive.Count) { exit 0 }; if ((-not $closedSent) -and ($i -ge 10)) { foreach ($p in $alive) { try { $po = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue; if ($po -and $po.MainWindowHandle -ne [IntPtr]::Zero) { [void]$po.CloseMainWindow() } } catch {} }; $closedSent = $true }; Start-Sleep -Milliseconds 150 }; $forced = $false; foreach ($m in $matched) { $c = @(Get-Chirpy) | Where-Object { $_.ProcessId -eq $m.ProcessId -and [string]$_.CreationDate -eq [string]$m.CreationDate -and $_.ExecutablePath -ieq $m.ExecutablePath -and [string]$_.CommandLine -eq [string]$m.CommandLine } | Select-Object -First 1; if ($c) { $forced = $true; Stop-Process -Id $c.ProcessId -Force -ErrorAction SilentlyContinue } }; Start-Sleep -Milliseconds 300; $rem = @(Get-Chirpy); $stuck = @($matched | Where-Object { $m = $_; $rem | Where-Object { $_.ProcessId -eq $m.ProcessId -and [string]$_.CreationDate -eq [string]$m.CreationDate } }); if ($forced -or $stuck.Count) { exit 1 }; exit 0"',
      '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
      AddFailure(UninstallPreFailures, 'running Chirpy process');
    if RegQueryStringValue(HKCU, RunKey, 'Chirpy', Value) then
      if Pos(Lowercase(Dir + '\'), Lowercase(Value)) > 0 then
        if not RegDeleteValue(HKCU, RunKey, 'Chirpy') then
          AddFailure(UninstallPreFailures, 'sign-in entry (Chirpy)');
    CleanOwnedSounds(UninstallPreFailures);
    DeleteData := AskDeleteData;
    if UninstallSilent then SilentText := 'True' else SilentText := 'False';
    if HasSwitch('/DELETEDATA') then DelSwitchText := 'True' else DelSwitchText := 'False';
    if HasSwitch('/KEEPDATA') then KeepSwitchText := 'True' else KeepSwitchText := 'False';
    if DeleteData then ChoiceText := 'True' else ChoiceText := 'False';
    Log('Uninstall target: ' + Dir + '; Silent=' + SilentText + '; /DELETEDATA=' + DelSwitchText + '; /KEEPDATA=' + KeepSwitchText + '; DeleteData=' + ChoiceText);
    if DeleteData then
    begin
      if not IsNotReparsePoint(Dir) then
      begin
        Log('Skipped redirect install folder during usUninstall data removal: ' + Dir);
        AddFailure(UninstallPreFailures, Dir);
      end
      else
        DeleteOwnedDataAndGenerated(Dir, UninstallPreFailures);
    end;
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    SetArrayLength(Failed, 0);
    for I := 0 to GetArrayLength(UninstallPreFailures) - 1 do
      AddFailure(Failed, UninstallPreFailures[I]);
    if not IsNotReparsePoint(Dir) then
    begin
      Log('Skipped redirect install folder ' + Dir);
      AddFailure(Failed, Dir);
    end
    else
    begin
      CleanOwnedPycache(Dir, Failed);
      CleanOwnedRuntimePycache(Dir, Failed);
      RemoveDir(Dir + '\ui');
      if DirExists(Dir + '\models') and IsNotReparsePoint(Dir + '\models') then
      begin
        if DirExists(Dir + '\models\parakeet-tdt-0.6b-v2') and IsNotReparsePoint(Dir + '\models\parakeet-tdt-0.6b-v2') then
          RemoveDir(Dir + '\models\parakeet-tdt-0.6b-v2');
        RemoveDir(Dir + '\models');
      end;
      TryDeleteOwnedFile(Dir, 'voicetool.log', Failed);
      TryDeleteOwnedFile(Dir, 'voicetool.log.1', Failed);
      TryDeleteOwnedFile(Dir, 'voicetool.log.2', Failed);
      if DeleteData then
      begin
        if (GetArrayLength(Failed) = 0) and OnlyMarkerOrEmpty(Dir, Marker) then
        begin
          TryDeleteOwnedFile(Dir, Marker, Failed);
          if GetArrayLength(Failed) = 0 then
            RemoveDir(Dir);
        end
        else
          Log('Preserved install marker in ' + Dir + ' because owned failures or leftover files remain');
      end;
    end;
    if GetArrayLength(Failed) > 0 then
    begin
      FailedList := '';
      for I := 0 to GetArrayLength(Failed) - 1 do
        FailedList := FailedList + '  - ' + Failed[I] + #13#10;
      Log('Uninstall could not remove owned items from ' + Dir + ': ' + FailedList);
      SuppressibleMsgBox('Chirpy could not remove these items from ' + Dir + ':' + #13#10 + #13#10 +
        FailedList + #13#10 + 'Close any program using them and remove them yourself if you do not want to keep them.',
        mbError, MB_OK, IDOK);
    end;
  end;
end;
