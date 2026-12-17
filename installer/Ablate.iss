#ifndef Payload
  #error Run installer/build.py to create the verified payload
#endif
#define AppVersion "0.7.0"
#define ProgId "Ablate.Project.1"
[Setup]
AppId={{AA0850E1-202B-4856-BD09-151A220B06E4}
AppName=Ablate
AppVersion={#AppVersion}
AppVerName=Ablate {#AppVersion} · LA-ICP-MS
DefaultDirName={autopf}\Ablate
DisableDirPage=yes
UsePreviousAppDir=no
DefaultGroupName=Ablate
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
MinVersion=10.0.17763
DisableProgramGroupPage=yes
ChangesAssociations=yes
WizardStyle=modern
SetupIconFile={#Payload}\icon.ico
UninstallDisplayIcon={app}\Ablate.exe
VersionInfoVersion={#AppVersion}.0
VersionInfoDescription=Ablate · LA-ICP-MS
OutputDir=output
OutputBaseFilename=Ablate_Setup_{#AppVersion}_x64
Compression=lzma2
SolidCompression=yes
CloseApplicationsFilter=Ablate.exe,SciSetup.exe,CoreUpdater.exe
RestartApplications=no
LanguageDetectionMethod=uilanguage
ShowLanguageDialog=yes
UsePreviousLanguage=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"; InfoBeforeFile: "before.en.txt"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"; InfoBeforeFile: "before.txt"

[CustomMessages]
english.DesktopTask=Create a desktop shortcut
russian.DesktopTask=Создать ярлык на рабочем столе
english.ProjectTask=Register .acf projects in Windows
russian.ProjectTask=Зарегистрировать проекты .acf в Windows
english.RemoveApp=Uninstall Ablate
russian.RemoveApp=Удалить Ablate
english.ProjectType=Ablate project · LA-ICP-MS
russian.ProjectType=Проект Ablate · LA-ICP-MS
english.ProjectDescription=LA-ICP-MS project analysis
russian.ProjectDescription=Анализ проектов LA-ICP-MS
english.StartApp=Launch Ablate using Sci
russian.StartApp=Запустить Ablate через Sci
english.AppFolder=Install Ablate in Program Files to enable independent core updates.
russian.AppFolder=Установите Ablate в каталог Program Files для независимого обновления ядра.
english.SciTitle=Sci environment
russian.SciTitle=Окружение Sci
english.SciSubtitle=Setup checks Python, Qt and RAR support for the current Windows account.
russian.SciSubtitle=Проверка Python, Qt и поддержки RAR для текущего пользователя Windows.
english.SciInstall=Install Sci environment
russian.SciInstall=Установить окружение Sci
english.SciCheck=Check again
russian.SciCheck=Проверить ещё раз
english.SciRarMissing=RAR support is missing
russian.SciRarMissing=Нужно добавить поддержку RAR
english.SciRarExplain=Click “Install Sci environment” to add UnRAR to Sci. The existing Python and Qt will be preserved.
russian.SciRarExplain=Нажмите «Установить окружение Sci», чтобы добавить UnRAR в Sci. Установленные Python и Qt сохранятся.
english.SciRarFailed=Could not install or verify UnRAR. Check access to repo.msys2.org and the Sci tools folder and try again.
russian.SciRarFailed=Не удалось установить или проверить UnRAR. Проверьте доступ к repo.msys2.org и папке Sci\tools. Затем повторите попытку.
english.SciChecking=Checking Python, Qt and RAR support…
russian.SciChecking=Проверяем Python, Qt и поддержку RAR…
english.SciLocal=Checking existing environments on this computer without downloading any files.
russian.SciLocal=Ищем совместимое окружение на этом компьютере без загрузки файлов.
english.SciMissing=No compatible Sci environment found
russian.SciMissing=Совместимое окружение Sci не найдено
english.SciExplain=Click “Install Sci environment”. Setup will download missing components from python.org, PyPI and MSYS2 to %LOCALAPPDATA%\Sci. Existing environments will be preserved.
russian.SciExplain=Нажмите «Установить окружение Sci». Мастер загрузит недостающие компоненты с python.org, PyPI и MSYS2 в %LOCALAPPDATA%\Sci. Существующие окружения сохранятся.
english.SciInstalling=Installing the Sci environment…
russian.SciInstalling=Устанавливаем окружение Sci…
english.SciWait=Downloading and verifying components may take several minutes. Please keep this window open.
russian.SciWait=Загрузка и проверка компонентов могут занять несколько минут. Не закрывайте это окно.
english.SciReady=The Sci environment is ready
russian.SciReady=Окружение Sci готово
english.SciReuse=Python, Qt and a RAR reader are available. No installation is needed. Click Next to continue.
russian.SciReuse=Python, Qt и чтение RAR доступны. Установка окружения не требуется. Нажмите «Далее».
english.SciDone=Python, Qt and RAR support have been verified. Click Next to continue installing Ablate.
russian.SciDone=Python, Qt и чтение RAR прошли проверку. Нажмите «Далее», чтобы продолжить установку Ablate.
english.SciFailed=Sci is not ready
russian.SciFailed=Окружение Sci не готово
english.SciLaunchError=Could not start the Sci setup helper.
russian.SciLaunchError=Не удалось запустить помощник подготовки Sci.
english.SciError=Sci is not ready (code %1). Check access to the Sci folder and try again.
russian.SciError=Окружение Sci не готово (код %1). Проверьте доступ к папке Sci и повторите попытку.
english.SciBusy=Sci setup is already in progress. Wait for it to finish and check again.
russian.SciBusy=Подготовка Sci уже идёт. Дождитесь окончания и повторите проверку.
english.SciFolder=The Sci folder contains an unexpected file or link, or all available locations are occupied. Check the folders in %LOCALAPPDATA%\Sci.
russian.SciFolder=В папке Sci обнаружен посторонний файл или ссылка, либо все доступные папки заняты. Проверьте содержимое %LOCALAPPDATA%\Sci.
english.SciNetwork=Could not download Python or install Qt. Check access to python.org, pypi.org and files.pythonhosted.org and try again.
russian.SciNetwork=Не удалось загрузить Python или установить Qt. Проверьте доступ к python.org, pypi.org и files.pythonhosted.org и повторите попытку.
english.SciArchive=The Python archive failed verification. Download it again by clicking “Install Sci environment”.
russian.SciArchive=Архив Python не прошёл проверку. Нажмите «Установить окружение Sci», чтобы загрузить его заново.
english.SciReturn=No compatible Sci environment found. Return to the Sci environment page and install it.
russian.SciReturn=Совместимое окружение Sci не найдено. Вернитесь на шаг «Окружение Sci» и установите его.

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopTask}"; Flags: checkedonce
Name: "projects"; Description: "{cm:ProjectTask}"; Flags: checkedonce

[Dirs]
Name: "{app}\Plugins"
Name: "{commonappdata}\SCI\Ablate\data"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{commonappdata}\SCI\Ablate\logs"; Permissions: users-modify; Flags: uninsneveruninstall

[Files]
#include Payload + "\payload.iss"

[UninstallDelete]
Type: files; Name: "{app}\Scientific Core\core-active.txt"
Type: files; Name: "{app}\Scientific Core\scientific_core-*-py3-none-any.whl"
Type: dirifempty; Name: "{app}\Scientific Core"
Type: files; Name: "{app}\Shell\active.txt"
Type: files; Name: "{app}\Shell\ablate_shell-*-py3-none-any.whl"
Type: dirifempty; Name: "{app}\Shell"

[Icons]
Name: "{group}\Ablate"; Filename: "{app}\Ablate.exe"; WorkingDir: "{app}"; IconFilename: "{app}\Ablate.exe"; AppUserModelID: "Ablate.LA.ICP.MS"
Name: "{autodesktop}\Ablate"; Filename: "{app}\Ablate.exe"; WorkingDir: "{app}"; IconFilename: "{app}\Ablate.exe"; AppUserModelID: "Ablate.LA.ICP.MS"; Tasks: desktopicon
Name: "{group}\{cm:RemoveApp}"; Filename: "{uninstallexe}"

[Registry]
Root: HKLM; Subkey: "Software\Classes\.acf"; ValueType: string; ValueName: ""; ValueData: "{#ProgId}"; Flags: createvalueifdoesntexist uninsdeletekeyifempty; Tasks: projects
Root: HKLM; Subkey: "Software\Classes\.acf\OpenWithProgids"; ValueType: string; ValueName: "{#ProgId}"; ValueData: ""; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: projects
Root: HKLM; Subkey: "Software\Classes\{#ProgId}"; ValueType: string; ValueName: ""; ValueData: "{cm:ProjectType}"; Flags: uninsdeletekey; Tasks: projects
Root: HKLM; Subkey: "Software\Classes\{#ProgId}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\Ablate.exe"",0"; Tasks: projects
Root: HKLM; Subkey: "Software\Classes\{#ProgId}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\Ablate.exe"" ""%1"""; Tasks: projects
Root: HKLM; Subkey: "Software\Ablate\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "Ablate"; Flags: uninsdeletekey; Tasks: projects
Root: HKLM; Subkey: "Software\Ablate\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "{cm:ProjectDescription}"; Tasks: projects
Root: HKLM; Subkey: "Software\Ablate\Capabilities"; ValueType: string; ValueName: "ApplicationIcon"; ValueData: """{app}\Ablate.exe"",0"; Tasks: projects
Root: HKLM; Subkey: "Software\Ablate\Capabilities\FileAssociations"; ValueType: string; ValueName: ".acf"; ValueData: "{#ProgId}"; Tasks: projects
Root: HKLM; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "Ablate"; ValueData: "Software\Ablate\Capabilities"; Flags: uninsdeletevalue; Tasks: projects

[Run]
Filename: "{app}\Ablate.exe"; Description: "{cm:StartApp}"; Flags: postinstall skipifsilent runasoriginaluser nowait unchecked

[Code]
var
  SciPage: TWizardPage;
  SciStatus, SciDetail: TNewStaticText;
  InstallSci, CheckSci: TNewButton;
  SciProgress: TNewProgressBar;
  SciFilesReady, SciReady, SciRunning: Boolean;

function RunSci(Params: String; var ExitCode: Integer): String;
begin
  Result := '';
  ExitCode := -1;
  if CompareText(ExpandConstant('{app}'), ExpandConstant('{autopf}\Ablate')) <> 0 then
  begin
    Result := CustomMessage('AppFolder');
    Exit;
  end;
  try
    if not SciFilesReady then
    begin
      ExtractTemporaryFile('SciSetup.exe');
      ExtractTemporaryFile('requirements.txt');
      ExtractTemporaryFile('app.json');
      ExtractTemporaryFile('sci.py');
      ExtractTemporaryFile('fast_start.py');
      ExtractTemporaryFile('rar_support.py');
      SciFilesReady := True;
    end;
    if not ExecAsOriginalUser(ExpandConstant('{tmp}\SciSetup.exe'), Params, ExpandConstant('{tmp}'),
                               SW_HIDE, ewWaitUntilTerminated, ExitCode) then
    begin
      Result := CustomMessage('SciLaunchError') + ' ' + SysErrorMessage(ExitCode);
      ExitCode := -1;
    end
    else if ExitCode <> 0 then
      case ExitCode of
        4: Result := CustomMessage('SciFolder');
        5: Result := CustomMessage('SciBusy');
        6, 9: Result := CustomMessage('SciNetwork');
        7: Result := CustomMessage('SciArchive');
        12: Result := CustomMessage('SciReturn');
        14: Result := CustomMessage('SciRarExplain');
        15: Result := CustomMessage('SciRarFailed');
      else
        Result := FmtMessage(CustomMessage('SciError'), [IntToStr(ExitCode)]);
      end;
  except
    Result := CustomMessage('SciLaunchError') + ' ' + GetExceptionMessage;
    ExitCode := -1;
  end;
  Log('SciSetup.exe ' + Params + ' exit code ' + IntToStr(ExitCode));
end;

procedure SetSciStatus(Title, Detail: String);
begin
  SciStatus.Caption := CustomMessage(Title);
  SciDetail.Caption := Detail;
  WizardForm.Refresh;
end;

procedure PrepareSci(Install: Boolean);
var
  ErrorText: String;
  ExitCode: Integer;
begin
  if SciRunning then Exit;
  SciRunning := True;
  SciReady := False;
  WizardForm.NextButton.Enabled := False;
  WizardForm.BackButton.Enabled := False;
  WizardForm.CancelButton.Enabled := False;
  InstallSci.Enabled := False;
  CheckSci.Enabled := False;
  SciProgress.Visible := True;
  try
    ErrorText := '';
    if Install then
    begin
      SetSciStatus('SciInstalling', CustomMessage('SciWait'));
      ErrorText := RunSci('--silent', ExitCode);
    end;
    if ErrorText = '' then
    begin
      SetSciStatus('SciChecking', CustomMessage('SciLocal'));
      ErrorText := RunSci('--check', ExitCode);
    end;
    SciReady := ErrorText = '';
    if SciReady then
    begin
      if Install then SetSciStatus('SciReady', CustomMessage('SciDone'))
      else SetSciStatus('SciReady', CustomMessage('SciReuse'));
    end
    else if ExitCode = 14 then
      SetSciStatus('SciRarMissing', CustomMessage('SciRarExplain'))
    else if ExitCode = 12 then
      SetSciStatus('SciMissing', CustomMessage('SciExplain'))
    else
      SetSciStatus('SciFailed', ErrorText);
  finally
    SciProgress.Visible := False;
    SciRunning := False;
    InstallSci.Enabled := not SciReady;
    CheckSci.Enabled := True;
    WizardForm.BackButton.Enabled := True;
    WizardForm.CancelButton.Enabled := True;
    WizardForm.NextButton.Enabled := SciReady;
  end;
end;

procedure SciButtonClick(Sender: TObject);
begin
  PrepareSci(Sender = InstallSci);
end;

procedure InitializeWizard;
begin
  SciPage := CreateCustomPage(wpSelectTasks, CustomMessage('SciTitle'), CustomMessage('SciSubtitle'));
  SciStatus := TNewStaticText.Create(SciPage);
  SciStatus.Parent := SciPage.Surface;
  SciStatus.Font.Style := [fsBold];
  SciStatus.AutoSize := False;
  SciStatus.WordWrap := True;
  SciStatus.Width := SciPage.SurfaceWidth;
  SciStatus.Height := ScaleY(28);
  SciStatus.Top := ScaleY(6);
  SciDetail := TNewStaticText.Create(SciPage);
  SciDetail.Parent := SciPage.Surface;
  SciDetail.AutoSize := False;
  SciDetail.WordWrap := True;
  SciDetail.Width := SciPage.SurfaceWidth;
  SciDetail.Top := ScaleY(34);
  SciDetail.Height := ScaleY(84);
  SciProgress := TNewProgressBar.Create(SciPage);
  SciProgress.Parent := SciPage.Surface;
  SciProgress.Top := SciDetail.Top + SciDetail.Height;
  SciProgress.Width := SciPage.SurfaceWidth;
  SciProgress.Height := ScaleY(10);
  SciProgress.Style := npbstMarquee;
  SciProgress.Visible := False;
  InstallSci := TNewButton.Create(SciPage);
  InstallSci.Parent := SciPage.Surface;
  InstallSci.Caption := CustomMessage('SciInstall');
  InstallSci.Font.Style := [fsBold];
  InstallSci.Top := SciProgress.Top + SciProgress.Height + ScaleY(12);
  InstallSci.Width := SciPage.SurfaceWidth * 3 div 5;
  InstallSci.Height := ScaleY(34);
  InstallSci.OnClick := @SciButtonClick;
  CheckSci := TNewButton.Create(SciPage);
  CheckSci.Parent := SciPage.Surface;
  CheckSci.Caption := CustomMessage('SciCheck');
  CheckSci.Left := InstallSci.Width + ScaleX(8);
  CheckSci.Width := SciPage.SurfaceWidth - CheckSci.Left;
  CheckSci.Top := InstallSci.Top;
  CheckSci.Height := InstallSci.Height;
  CheckSci.OnClick := @SciButtonClick;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := WizardSilent and (PageID = SciPage.ID);
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if not WizardSilent and (CurPageID = SciPage.ID) then PrepareSci(False);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := WizardSilent or (CurPageID <> SciPage.ID) or (SciReady and not SciRunning);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
begin
  { Interactive downloads require the Sci button. Always recheck just before copying. }
  Result := '';
  if WizardSilent then Result := RunSci('--silent', ExitCode);
  if Result = '' then Result := RunSci('--check', ExitCode);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Existing: String;
begin
  if CurUninstallStep = usUninstall then
    if RegQueryStringValue(HKLM, 'Software\Classes\.acf', '', Existing) then
      if Existing = '{#ProgId}' then
        RegDeleteValue(HKLM, 'Software\Classes\.acf', '');
end;
