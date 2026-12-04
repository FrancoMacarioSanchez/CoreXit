# Actualizaciones desde el Hub

El Hub (Desarrolladores → **Actualizaciones**) muestra los commits nuevos de cada sistema y, cuando un
desarrollador lo autoriza con su código de 2FA, hace `git pull` → dependencias → migraciones → build →
`collectstatic` → reinicio de los servicios → chequeo de salud. Todo queda registrado (quién, qué versión, log).

## Cómo está armado (seguridad)

- El Hub **no** ejecuta comandos: solo llama, con `sudo`, a `/usr/local/sbin/corex-deploy`.
- Qué se ejecuta lo define **solo** `/etc/corex-deploy/servicios.ini` (de root). El Hub no puede pasar
  comandos, rutas ni ramas: únicamente el sha que vio el desarrollador. El agente verifica que sea un avance
  *fast-forward* de la rama configurada y que nadie haya tocado archivos a mano en el servidor.
- git/pip/npm/manage.py corren como el **dueño del repo**, nunca como root.
- El despliegue corre en una unidad aparte de systemd, así sobrevive al reinicio del propio Hub.
- Para autorizar hace falta: superusuario o el permiso «Puede autorizar actualizaciones de los sistemas»
  **y** la verificación en dos pasos activa (se pide el código en cada actualización).
- «Deshacer la última» vuelve el código a la versión anterior y reinicia (no revierte migraciones).

## Instalar (una vez)

```bash
cd /opt/corexit/web/app
sudo bash deploy/actualizaciones/instalar.sh      # detecta el usuario de corexit-web
sudo nano /etc/corex-deploy/servicios.ini          # revisá rutas, servicios y salud_url de cada sistema
sudo corex-deploy estado gestionar --revisar       # prueba manual (JSON)
```

El usuario dueño de cada repo tiene que poder hacer `git fetch` sin pedir clave (deploy key o token).

## Agregar o sacar un sistema

Editá `/etc/corex-deploy/servicios.ini` (las claves están explicadas arriba del archivo). `habilitado = no` lo
oculta del Hub. Los cambios se ven en la próxima revisión (cada 15 min o con «Buscar actualizaciones»).

## Archivos

| Qué | Dónde |
|---|---|
| Agente | `/usr/local/sbin/corex-deploy` |
| Configuración | `/etc/corex-deploy/servicios.ini` |
| Logs y estado | `/var/lib/corex-deploy/<sistema>/` |
| Permiso sudo | `/etc/sudoers.d/corex-deploy` |
| Revisión automática | `corexit-actualizaciones.timer` (cada 15 min, avisa por push) |
