# The nixpkgs attributes named in the store catalog that are missing or do not evaluate.
# Takes a package set and returns a list; [ ] means the catalog is good.
#   nix eval --impure --json --expr \
#     'import ./tests/store-attrs.nix (builtins.getFlake (toString ./.)).nixosConfigurations.heap-desktop.pkgs'
pkgs:
let
  lib = pkgs.lib;
  # unfree apps are allowed on HeapOS, so don't report them as broken
  full =
    if pkgs.config.allowUnfree or false then pkgs
    else import pkgs.path { inherit (pkgs.stdenv.hostPlatform) system; config.allowUnfree = true; };
  catalog = builtins.fromJSON (builtins.readFile ../apps/store/catalog.json);
  attrs = map (app: app.nix) (builtins.filter (app: app.nix != null) catalog.apps);
  # drvPath, not just the name: it also catches insecure and broken packages
  works = attr:
    let path = lib.splitString "." attr; in
    lib.hasAttrByPath path full
    && (builtins.tryEval (lib.getAttrFromPath path full).drvPath).success;
in builtins.filter (attr: !(works attr)) attrs
