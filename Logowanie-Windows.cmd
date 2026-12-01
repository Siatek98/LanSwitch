@echo off
setlocal
chcp 65001 >nul
title LanSwitch - logowanie Windows
set "app=%ProgramFiles%\Deskflow\deskflow.exe"
set "hostip=%~1"
if not defined hostip if exist "%~dp0lanswitch-host.txt" set /p hostip=<"%~dp0lanswitch-host.txt"
if not defined hostip set /p hostip=Adres IP komputera z Linuksem: 
if not defined hostip exit /b 1
set "port=24821"
set "regpath=HKCU\Software\Deskflow\Deskflow"
echo Profil logowania: %hostip%:%port%, komputer windows-laptop.
echo Na Linuksie w panelu LanSwitch wybierz "Logowanie Windows (Deskflow)".
echo Na laptopie zamknij zwyklego klienta LanSwitch.
if exist "%app%" goto configure
echo Potrzebny jest oficjalny Deskflow z instalatora MSI i jego usluga Windows.
where winget >nul 2>nul
if errorlevel 1 goto download
winget install --id Deskflow.Deskflow --exact --source winget --interactive
if not exist "%app%" goto download
:configure
if exist "%ProgramFiles%\Deskflow\settings\Deskflow.conf" goto manual
tasklist /fi "IMAGENAME eq deskflow.exe" /fo csv /nh | findstr /i /c:"deskflow.exe" >nul
if not errorlevel 1 (
  echo W Deskflow wybierz File - Quit, a nastepnie nacisnij klawisz w tym oknie.
  pause >nul
  tasklist /fi "IMAGENAME eq deskflow.exe" /fo csv /nh | findstr /i /c:"deskflow.exe" >nul && goto manual
)
reg add "%regpath%\core" /v computerName /t REG_SZ /d windows-laptop /f >nul || goto manual
reg add "%regpath%\core" /v coreMode /t REG_DWORD /d 1 /f >nul || goto manual
reg add "%regpath%\core" /v processMode /t REG_DWORD /d 0 /f >nul || goto manual
reg add "%regpath%\core" /v port /t REG_DWORD /d %port% /f >nul || goto manual
reg add "%regpath%\client" /v remoteHost /t REG_SZ /d %hostip% /f >nul || goto manual
reg add "%regpath%\security" /v tlsEnabled /t REG_SZ /d true /f >nul || goto manual
reg add "%regpath%\security" /v checkPeerFingerprints /t REG_SZ /d true /f >nul || goto manual
reg add "%regpath%\gui" /v autoHide /t REG_SZ /d false /f >nul || goto manual
start "" "%app%"
echo W Deskflow sprawdz Client i Service. Kliknij Start, jesli klient jest zatrzymany.
echo Przy pierwszym polaczeniu porownaj odciski certyfikatow na obu ekranach.
pause
exit /b 0
:download
echo Zainstaluj Windows x64 MSI z oficjalnej strony, a nastepnie uruchom ten plik ponownie.
start "" "https://github.com/deskflow/deskflow/releases/latest"
pause
exit /b 1
:manual
echo W aplikacji Deskflow z instalatora MSI ustaw Client, Service, nazwe windows-laptop,
echo adres serwera %hostip%, port %port% oraz TLS. Kliknij Start.
pause
exit /b 1
