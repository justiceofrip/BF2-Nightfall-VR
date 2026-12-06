@echo off
rem Builds PS2Light (x86) as dinput8.dll. Needs Visual Studio C++ tools + Windows SDK (fxc).
setlocal
call "C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvars32.bat" >nul || exit /b 1
cd /d "%~dp0"
if not exist build mkdir build
for %%E in (ps_bloom_prep ps_box4 ps_gauss7 ps_up4 ps_composite ps_copy ps_deferred_lights ps_lamp3d) do (
  fxc /nologo /O3 /T ps_3_0 /E %%E /Vn g_%%E /Fh build\sh_%%E.h src\shaders.hlsl >nul || exit /b 1
)
for %%E in (vs_fullscreen vs_lamp3d) do (
  fxc /nologo /O3 /T vs_3_0 /E %%E /Vn g_%%E /Fh build\sh_%%E.h src\shaders.hlsl >nul || exit /b 1
)
cl /nologo /O2 /MT /EHsc /W3 /DNDEBUG /Ibuild src\main.cpp src\postfx.cpp src\fxpatch.cpp /Fobuild\ /Fe:build\dinput8.dll /LD ^
   /link /DEF:src\dinput8.def d3d9.lib user32.lib || exit /b 1
echo BUILD OK
