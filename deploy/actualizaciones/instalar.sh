#!/usr/bin/env bash
# Instala el agente de actualizaciones de CoreX en el VPS.
# Uso (desde la carpeta del Hub):  sudo bash deploy/actualizaciones/instalar.sh [usuario-del-hub]
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Correlo con sudo."; exit 1; }
AQUI="$(cd "$(dirname "$0")" && pwd)"
APP="$(cd "$AQUI/../.." && pwd)"

HUB_USER="${1:-$(systemctl show -p User --value corexit-web 2>/dev/null || true)}"
HUB_USER="${HUB_USER:-root}"
echo "→ Usuario que corre el Hub: $HUB_USER"

install -m 755 -o root -g root "$AQUI/corex-deploy" /usr/local/sbin/corex-deploy
install -d -m 755 -o root -g root /etc/corex-deploy
if [ ! -f /etc/corex-deploy/servicios.ini ]; then
    install -m 644 -o root -g root "$AQUI/servicios.ini" /etc/corex-deploy/servicios.ini
    echo "→ Creado /etc/corex-deploy/servicios.ini (revisalo)"
else
    echo "→ /etc/corex-deploy/servicios.ini ya existía: no se tocó (el ejemplo nuevo está en $AQUI/servicios.ini)"
fi
install -d -m 750 -o root -g root /var/lib/corex-deploy

if [ "$HUB_USER" != "root" ]; then
    TMP="$(mktemp)"
    cat > "$TMP" <<SUDO
# CoreX Hub: el Hub solo puede pedirle acciones al agente de actualizaciones.
Defaults!/usr/local/sbin/corex-deploy !requiretty, env_reset
$HUB_USER ALL=(root) NOPASSWD: /usr/local/sbin/corex-deploy
SUDO
    visudo -cf "$TMP" >/dev/null
    install -m 440 -o root -g root "$TMP" /etc/sudoers.d/corex-deploy
    rm -f "$TMP"
    echo "→ Permiso sudo para $HUB_USER (solo /usr/local/sbin/corex-deploy)"
fi

if [ "$(systemctl show -p NoNewPrivileges --value corexit-web 2>/dev/null)" = "yes" ]; then
    echo "⚠ corexit-web tiene NoNewPrivileges=yes: sudo no va a funcionar desde el Hub."
    echo "  Sacalo de /etc/systemd/system/corexit-web.service y corré: systemctl daemon-reload"
fi

# Revisión automática de novedades cada 15 minutos (avisa a los desarrolladores)
sed "s/^User=.*/User=$HUB_USER/" "$APP/deploy/systemd/corexit-actualizaciones.service" > /etc/systemd/system/corexit-actualizaciones.service
cp "$APP/deploy/systemd/corexit-actualizaciones.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now corexit-actualizaciones.timer >/dev/null

echo "→ Sistemas que ve el agente:"
if [ "$HUB_USER" = "root" ]; then /usr/local/sbin/corex-deploy lista; else sudo -u "$HUB_USER" sudo -n /usr/local/sbin/corex-deploy lista; fi
echo
echo "✔ Listo. En el Hub: Desarrolladores → Actualizaciones."
