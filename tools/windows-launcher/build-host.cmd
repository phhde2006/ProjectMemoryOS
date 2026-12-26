@echo off
setlocal
call "%~1\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
rc.exe /nologo /c65001 /fo "build\DesktopHost.res" "DesktopHost.rc" || exit /b 1
cl.exe /nologo /std:c++17 /utf-8 /W4 /WX /O2 /MT /EHsc /guard:cf /DUNICODE /D_UNICODE ^
  /Fo"build\DesktopHost.obj" "DesktopHost.cpp" "build\DesktopHost.res" ^
  /link /SUBSYSTEM:WINDOWS /MACHINE:X64 /MANIFEST:NO /DYNAMICBASE /NXCOMPAT /GUARD:CF ^
  /IMPLIB:"build\DesktopHost.lib" /OUT:"build\ProjectMemoryOS.Desktop.exe" version.lib shell32.lib
exit /b %errorlevel%
