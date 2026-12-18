#!/bin/bash
# heap-super: the Super key pressed and let go on its own, as the Command key is on a Mac.
# It opens the grid of all apps; pressed again it closes what is open instead: the control center,
# a menu in the bar, or the grid itself.
layers=$(hyprctl layers 2>/dev/null || true)
if printf '%s' "$layers" | grep -q 'namespace: heap-control,'; then
  gapplication action org.heapos.Dock close-panel
elif printf '%s' "$layers" | grep -q 'namespace: nwg-drawer'; then
  nwg-drawer -close
else
  gapplication action org.heapos.Dock close-panel 2>/dev/null || true
  heap-apps
fi
