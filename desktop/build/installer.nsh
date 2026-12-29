# What Bea-Setup.exe looks like. electron-builder's own is the bare dialog of
# nsis; this makes of it one window of hers, build/windows/window.html, with the
# progress bar in it. It asks nothing: it starts, installs for this person only,
# opens her and goes away.

ManifestDPIAware true

!include LogicLib.nsh
!include WinMessages.nsh
!include nsDialogs.nsh

# for this person only, which is what needs no administrator
!macro customInstallMode
  StrCpy $isForceCurrentInstall "1"
!macroend

!macro customUnWelcomePage
  !define MUI_WELCOMEPAGE_TITLE "Remove the Bea app?"
  !define MUI_WELCOMEPAGE_TEXT "Only the app goes. Bea stays in her folder, projectBEA, with everything she remembers: install the app again and it finds her there.$\r$\n$\r$\nIf you want her gone for good, delete that folder too.$\r$\n$\r$\nTurn her off first, if she is on."
  !insertmacro MUI_UNPAGE_WELCOME
!macroend

!ifndef BUILD_UNINSTALLER

AutoCloseWindow true
Caption "Installing Bea"
!define MUI_CUSTOMFUNCTION_GUIINIT herWindow

# the picture, and where the line of the progress is on it, in points
!define HER_WIDTH 680
!define HER_HEIGHT 360
!define BAR_LEFT 304
!define BAR_TOP 234
!define BAR_WIDTH 328
!define BAR_HEIGHT 8
# colours are blue, green, red here
!define BAR_COLOR 0x2D26A3
!define BAR_BEHIND 0xB3BFE2

Var herScale
Var herPicture
Var herWide
Var herHigh

!macro inPixels RESULT POINTS
  IntOp ${RESULT} ${POINTS} * $herScale
  IntOp ${RESULT} ${RESULT} / 100
!macroend

# the last thing before the page with the progress: mui gives this to the next page it meets
!macro customPageAfterChangeDir
  !define MUI_PAGE_CUSTOMFUNCTION_SHOW herPage
!macroend

# nothing after the installation: she is open already
!macro customFinishPage
!macroend

!macro customInstall
  ${IfNot} ${Silent}
    HideWindow
    ${StdUtils.ExecShellAsUser} $0 "$launchLink" "open" ""
  ${EndIf}
!macroend

!macro customHeader
  Function herWindow
    System::Call 'user32::GetDC(p 0) p .r0'
    System::Call 'gdi32::GetDeviceCaps(p r0, i 88) i .r1'
    System::Call 'user32::ReleaseDC(p 0, p r0)'
    # 96 dots to the inch is 100%, and there is a picture for each step up to 200
    IntOp $herScale $1 * 100
    IntOp $herScale $herScale / 96
    ${If} $herScale >= 200
      StrCpy $herScale 200
    ${ElseIf} $herScale >= 175
      StrCpy $herScale 175
    ${ElseIf} $herScale >= 150
      StrCpy $herScale 150
    ${ElseIf} $herScale >= 125
      StrCpy $herScale 125
    ${Else}
      StrCpy $herScale 100
    ${EndIf}
    !insertmacro inPixels $herWide ${HER_WIDTH}
    !insertmacro inPixels $herHigh ${HER_HEIGHT}

    InitPluginsDir
    File "/oname=$PLUGINSDIR\her-100.png" "${BUILD_RESOURCES_DIR}\windows\window-100.png"
    File "/oname=$PLUGINSDIR\her-125.png" "${BUILD_RESOURCES_DIR}\windows\window-125.png"
    File "/oname=$PLUGINSDIR\her-150.png" "${BUILD_RESOURCES_DIR}\windows\window-150.png"
    File "/oname=$PLUGINSDIR\her-175.png" "${BUILD_RESOURCES_DIR}\windows\window-175.png"
    File "/oname=$PLUGINSDIR\her-200.png" "${BUILD_RESOURCES_DIR}\windows\window-200.png"
    System::Call '*(i 1, p 0, i 0, i 0) p .r0'
    System::Call 'gdiplus::GdiplusStartup(*p .r1, p r0, p 0)'
    System::Free $0
    System::Call 'gdiplus::GdipCreateBitmapFromFile(w "$PLUGINSDIR\her-$herScale.png", *p .r2)'
    System::Call 'gdiplus::GdipCreateHBITMAPFromBitmap(p r2, *p .r3, i 0xFFFFFFFF)'
    StrCpy $herPicture $3
    System::Call 'gdiplus::GdipDisposeImage(p r2)'

    # the buttons, the header and the lines of nsis
    FindWindow $0 "" "" $HWNDPARENT
    ${While} $0 <> 0
      ShowWindow $0 ${SW_HIDE}
      FindWindow $0 "" "" $HWNDPARENT $0
    ${EndWhile}

    # no title bar: only the picture, in the middle of the screen without the taskbar
    System::Call 'user32::SetWindowLong(p $HWNDPARENT, i ${GWL_STYLE}, i 0x82000000)'
    System::Call '*(i, i, i, i) p .r0'
    System::Call 'user32::SystemParametersInfo(i 48, i 0, p r0, i 0)'
    System::Call '*$0(i .r1, i .r2, i .r3, i .r4)'
    System::Free $0
    IntOp $1 $1 + $3
    IntOp $1 $1 - $herWide
    IntOp $1 $1 / 2
    IntOp $2 $2 + $4
    IntOp $2 $2 - $herHigh
    IntOp $2 $2 / 2
    System::Call 'user32::SetWindowPos(p $HWNDPARENT, p 0, i r1, i r2, i $herWide, i $herHigh, i 0x20)'
    # round corners and a shadow, where windows has them (11)
    System::Call 'dwmapi::DwmSetWindowAttribute(p $HWNDPARENT, i 33, *i 2, i 4)'
  FunctionEnd

  Function herPage
    # nsis brings its buttons back with every page
    GetDlgItem $0 $HWNDPARENT 1
    ShowWindow $0 ${SW_HIDE}
    GetDlgItem $0 $HWNDPARENT 2
    ShowWindow $0 ${SW_HIDE}
    GetDlgItem $0 $HWNDPARENT 3
    ShowWindow $0 ${SW_HIDE}

    FindWindow $0 "#32770" "" $HWNDPARENT
    System::Call 'user32::MoveWindow(p r0, i 0, i 0, i $herWide, i $herHigh, i 0)'
    # the text above the bar, the list, and the button for it
    GetDlgItem $1 $0 1006
    ShowWindow $1 ${SW_HIDE}
    GetDlgItem $1 $0 1016
    ShowWindow $1 ${SW_HIDE}
    GetDlgItem $1 $0 1027
    ShowWindow $1 ${SW_HIDE}

    # a child that shows a bitmap, and leaves the bar above it alone
    System::Call 'user32::CreateWindowEx(i 0, w "STATIC", w "", i 0x5400000E, i 0, i 0, i $herWide, i $herHigh, p r0, p 0, p 0, p 0) p .r1'
    SendMessage $1 0x172 0 $herPicture
    System::Call 'user32::SetWindowPos(p r1, p 1, i 0, i 0, i 0, i 0, i 0x13)'

    GetDlgItem $2 $0 1004
    # flat and in one piece, in her colours: the theme would paint it green
    System::Call 'uxtheme::SetWindowTheme(p r2, w "", w "")'
    System::Call 'user32::SetWindowLong(p r2, i ${GWL_STYLE}, i 0x54000001)'
    System::Call 'user32::SetWindowLong(p r2, i ${GWL_EXSTYLE}, i 0)'
    SendMessage $2 0x409 0 ${BAR_COLOR}
    SendMessage $2 0x2001 0 ${BAR_BEHIND}
    !insertmacro inPixels $3 ${BAR_LEFT}
    !insertmacro inPixels $4 ${BAR_TOP}
    !insertmacro inPixels $5 ${BAR_WIDTH}
    !insertmacro inPixels $6 ${BAR_HEIGHT}
    System::Call 'user32::SetWindowPos(p r2, p 0, i r3, i r4, i r5, i r6, i 0x20)'
    IntOp $7 $5 + 1
    IntOp $8 $6 + 1
    System::Call 'gdi32::CreateRoundRectRgn(i 0, i 0, i r7, i r8, i r6, i r6) p .r9'
    System::Call 'user32::SetWindowRgn(p r2, p r9, i 1)'
  FunctionEnd
!macroend

!endif
