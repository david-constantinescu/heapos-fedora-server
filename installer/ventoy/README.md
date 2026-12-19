# The HeapOS multi-boot stick (Ventoy)

One stick with every HeapOS image and a HeapOS boot menu, made from macOS.

1. Unpack a `ventoy-*-linux.tar.gz` from Ventoy's releases.
2. `sudo python3 make-stick.py ventoy-X.Y.Z <size in bytes> "<media name>"` (erases the stick).
3. Theme: `python3 theme.py out <logo.png>`; make `regular`, `bold`, `title`, `small` `.pf2` with
   `grub-mkfont` (sizes 22, 22 bold, 54 bold, 16 of DejaVu Sans); fill the `@…@` names into
   `lib/grub-theme.txt` as `out/theme.txt`.
4. Copy to the stick: `out/*` to `ventoy/theme/heapos/`, `ventoy.json` to `ventoy/`, the images to `HeapOS/x86_64/`
   and `HeapOS/arm64/` under the names listed in `ventoy.json` (each kind of computer is only shown its own).

Ventoy (GPL-3.0) is not part of this repository.
