#!/bin/bash
# lib.sh — colores y helpers compartidos por todos los scripts de ProyectinesCraft.
# No se ejecuta solo: los otros scripts lo cargan con `source`.

# Colores
R='\033[0;31m'
G='\033[0;32m'
Y='\033[0;33m'
C='\033[0;36m'
M='\033[0;35m'
NC='\033[0m'
B='\033[1m'

titulo() { echo -e "\n${C}${B}[*] $1${NC}"; }
ok() { echo -e "${G}[+] $1${NC}"; }
err() { echo -e "${R}[-] $1${NC}"; }
warn() { echo -e "${Y}[!] $1${NC}"; }
info() { echo -e "${M}[~] $1${NC}"; }
pausa() {
  echo -e "${Y}Presiona Enter para continuar...${NC}"
  read -r
}

# Raíz del repo, sin importar desde dónde se llame el script
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
