; An update started from the Update button runs hidden (/S), which looks like Shtudio just vanished. Show the installer's
; own small progress window instead; it opens Shtudio when it's done. Updating as Shtudio closes stays hidden (nobody waits).
!macro customInit
  ${if} ${isUpdated}
  ${andIf} ${isForceRun}
    SetSilent normal
  ${endIf}
!macroend
