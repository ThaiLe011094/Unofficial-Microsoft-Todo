{ pkgs ? import <nixpkgs> {} }:

# Provides the GTK/graphics stack the prebuilt Flet desktop client (a foreign,
# non-Nix binary) needs via nix-ld. Used by ./run when it detects NixOS.
let
  libs = with pkgs; [
    libsecret
    libepoxy
    gtk3
    at-spi2-core
    cairo
    pango
    gdk-pixbuf
    glib
    libglvnd
    mesa
    libx11
    libxkbcommon
    fontconfig
    freetype
    dbus
  ];
in
pkgs.mkShell {
  buildInputs = libs;

  shellHook = ''
    export NIX_LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath libs}:''${NIX_LD_LIBRARY_PATH:-}"
    export SSL_CERT_FILE="''${SSL_CERT_FILE:-/etc/ssl/certs/ca-certificates.crt}"
  '';
}
