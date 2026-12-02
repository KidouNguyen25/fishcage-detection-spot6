; Compile only after build_offline_release.py has populated installer\build.
#define AppName "SPOT6 Cage Detection"
#define AppVersion "0.6.0"
#ifndef Edition
  #define Edition "Traditional"
#endif
#ifndef BuildRoot
  #define BuildRoot "build-0.6.0-" + Edition
#endif
#ifndef StageRoot
  #define StageRoot "{tmp}\SPOT6Release-0.6.0-" + Edition
#endif
#ifndef Parallel
  #define Parallel "0"
#endif
#ifndef Online
  #define Online "0"
#endif
#if Online == "1"
  #define OnlineSuffix "-Online"
#else
  #define OnlineSuffix ""
#endif

#if Parallel == "1"
  #if Edition == "AI"
    #define VariantPluginId "spot6_cage_detection_ai"
    #define VariantAppId "{{34D8A3D1-4F61-4E8B-9C2E-7B5A1D6F83C4}"
    #define VariantAppIdPlain "34D8A3D1-4F61-4E8B-9C2E-7B5A1D6F83C4"
    #define VariantDataDir "{localappdata}\SPOT6CageDetection-AI"
    #define VariantAppName "SPOT6 Cage Detection AI (Parallel)"
    #define VariantRegKey "Software\SPOT6CageDetectionAI"
    #define VariantOutputSuffix "-Parallel"
  #else
    #define VariantPluginId "spot6_cage_detection_traditional"
    #define VariantAppId "{{F2D6C978-0E5E-4B5C-8D24-7C22B2DB9A11}"
    #define VariantAppIdPlain "F2D6C978-0E5E-4B5C-8D24-7C22B2DB9A11"
    #define VariantDataDir "{localappdata}\SPOT6CageDetection-Traditional"
    #define VariantAppName "SPOT6 Cage Detection Traditional (Parallel)"
    #define VariantRegKey "Software\SPOT6CageDetectionTraditional"
    #define VariantOutputSuffix "-Parallel"
  #endif
#else
  #define VariantPluginId "spot6_cage_detection"
  #define VariantAppId "{{6E46C72B-A9D4-438B-AF6F-864A08F251F4}"
  #define VariantAppIdPlain "6E46C72B-A9D4-438B-AF6F-864A08F251F4"
  #define VariantDataDir "{localappdata}\SPOT6CageDetection"
  #define VariantAppName "SPOT6 Cage Detection"
  #define VariantRegKey "Software\SPOT6CageDetection"
  #define VariantOutputSuffix ""
#endif

[Setup]
AppId={#VariantAppId}
AppName={#VariantAppName}
AppVersion={#AppVersion}
DefaultDirName={#VariantDataDir}
DefaultGroupName={#VariantAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
OutputDir={#BuildRoot}\installer
OutputBaseFilename=SPOT6CageDetectionSetup-{#AppVersion}-{#Edition}{#VariantOutputSuffix}{#OnlineSuffix}-x64
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
VersionInfoVersion={#AppVersion}.0
VersionInfoProductVersion={#AppVersion}
VersionInfoCompany=Nhóm nghiên cứu vùng bờ
VersionInfoDescription=SPOT6 Cage Detection offline installer

[Files]
#if Edition == "AI"
Source: "{#BuildRoot}\payload\data\*"; DestDir: "{#StageRoot}\data"; Flags: recursesubdirs createallsubdirs ignoreversion deleteafterinstall
#else
Source: "{#BuildRoot}\payload\data\*"; DestDir: "{#StageRoot}\data"; Flags: recursesubdirs createallsubdirs ignoreversion deleteafterinstall
#endif
Source: "{#BuildRoot}\recovery\data\*"; DestDir: "{#StageRoot}\data\recovery\data"; Flags: recursesubdirs createallsubdirs ignoreversion deleteafterinstall
Source: "{#BuildRoot}\recovery\plugin\*"; DestDir: "{#StageRoot}\data\recovery\plugin"; Flags: recursesubdirs createallsubdirs ignoreversion deleteafterinstall
Source: "install_profiles.ps1"; DestDir: "{#StageRoot}\data\installer"; Flags: ignoreversion deleteafterinstall
Source: "uninstall_profiles.ps1"; DestDir: "{#StageRoot}\data\installer"; Flags: ignoreversion deleteafterinstall
Source: "verify_install.py"; DestDir: "{#StageRoot}\data\installer"; Flags: ignoreversion deleteafterinstall
Source: "verify_install.ps1"; DestDir: "{#StageRoot}\data\installer"; Flags: ignoreversion deleteafterinstall
Source: "install_release.ps1"; DestDir: "{#StageRoot}\bootstrap"; Flags: ignoreversion deleteafterinstall
#if Online == "1"
Source: "online_runtime.ps1"; DestDir: "{#StageRoot}\data\installer"; Flags: ignoreversion deleteafterinstall
Source: "online_runtime.json"; DestDir: "{#StageRoot}\data\installer"; Flags: ignoreversion deleteafterinstall
#endif

[Registry]
; Nguon QGIS dung luc cai: trinh go khong nhan lai tham so dong lenh.
Root: HKCU; Subkey: "{#VariantRegKey}"; Flags: uninsdeletekey

[Code]
; QGIS detection/profile creation is validated transactionally by install_profiles.ps1.

const
  QgisRootRegKey = '{#VariantRegKey}';

var
  PostInstallFailed: Boolean;
  PostInstallError: String;

procedure ExitProcess(uExitCode: UINT); external 'ExitProcess@kernel32.dll stdcall';

// A trailing separator would escape the closing quote of the PowerShell argument.
function TrimTrailingSeparators(const Value: String): String;
begin
  Result := Trim(Value);
  while (Length(Result) > 1) and (Result[Length(Result)] = '\') do
    Result := Copy(Result, 1, Length(Result) - 1);
end;

function GetQgisRoot: String;
begin
  Result := ExpandConstant('{param:QGISROOT|}');
  if Result = '' then
    Result := ExpandConstant('{userappdata}\QGIS');
  Result := TrimTrailingSeparators(Result);
end;

// The uninstaller does not receive the install-time command line, so a QGIS root
// given with /QGISROOT has to be persisted or uninstall silently cleans the wrong
// profile tree and leaves the plugin enabled.
function GetInstalledQgisRoot: String;
var
  RegistryValue: String;
begin
  Result := '';
  if RegQueryStringValue(HKCU, QgisRootRegKey, 'QgisRoot', RegistryValue) then
    Result := TrimTrailingSeparators(RegistryValue);
  if Result = '' then
    Result := TrimTrailingSeparators(ExpandConstant('{userappdata}\QGIS'));
end;

procedure RunChecked(const Filename, Parameters, LabelText: String);
var
  ResultCode: Integer;
begin
  ResultCode := -1;
  if not Exec(Filename, Parameters, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    RaiseException(LabelText + ' could not start.');
  if ResultCode <> 0 then
    RaiseException(LabelText + ' failed with exit code ' + IntToStr(ResultCode) + '.');
end;

procedure RunRequiredPostInstall;
var
  FailureInjection: String;
begin
  FailureInjection := ExpandConstant('{param:SPOT6FAIL|}');
  RunChecked(
    ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{#StageRoot}\bootstrap\install_release.ps1') +
    '" -StagedRoot "' + ExpandConstant('{#StageRoot}\data') +
    '" -AppRoot "' + ExpandConstant('{app}') +
    '" -QgisRoot "' + GetQgisRoot +
    '" -FailureInjection "' + FailureInjection + '"',
    'QGIS profile installation and release verification'
  );
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    try
      RunRequiredPostInstall;
      RegWriteStringValue(HKCU, QgisRootRegKey, 'QgisRoot', GetQgisRoot);
      CopyFile(
        ExpandConstant('{srcexe}'),
        ExpandConstant('{app}\recovery\SPOT6CageDetectionSetup.exe'),
        False
      );
    except
      PostInstallFailed := True;
      PostInstallError := GetExceptionMessage;
      Log('Post-install failure: ' + PostInstallError);
      try
        RegDeleteKeyIncludingSubkeys(
          HKCU,
          'Software\Microsoft\Windows\CurrentVersion\Uninstall\{' + '{#VariantAppIdPlain}' + '}_is1'
        );
      except
        Log('Could not remove the failed-install uninstall key: ' + GetExceptionMessage);
      end;
      if DirExists(ExpandConstant('{app}')) then
        if not DelTree(ExpandConstant('{app}'), True, True, True) then
          Log('Could not remove the failed-install app tree.');
    end;
  end;
end;

procedure DeinitializeSetup;
begin
  if PostInstallFailed then begin
    Log('Post-install verification failed. The installation was rolled back.');
    Log(PostInstallError);
    ExitProcess(1);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    RunChecked(
      ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -ExecutionPolicy Bypass -File "' +
      ExpandConstant('{app}\installer\uninstall_profiles.ps1') +
      '" -QgisRoot "' + GetInstalledQgisRoot +
      '" -PluginId "' + '{#VariantPluginId}' +
      '" -AppRoot "' + ExpandConstant('{app}') + '"',
      'SPOT6 profile and managed-file cleanup'
    );
end;
