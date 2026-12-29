# Kpitan Apps

Hub público de distribución de **Kpitan Games / Kpitan Apps** (sin código fuente):

- **Portal web**: https://kpitan022.github.io/apps/
- **Repositorio F-Droid (Android)**: `https://kpitan022.github.io/apps/repo`
- **Catálogo JSON**: https://kpitan022.github.io/apps/apps.json
- **Binarios de escritorio (Linux / Windows / macOS)**: [GitHub Releases](https://github.com/kpitan022/apps/releases)

## Fingerprint SHA-256 (F-Droid)

```text
B9:94:E1:42:02:6D:0D:76:DB:43:1E:CB:1B:92:2F:2D:6B:AC:3D:17:E2:BF:55:1B:85:78:EC:27:84:D5:D3:45
```

## Cómo instalar en Android (F-Droid)

1. Instalá **F-Droid**, **Droid-ify** o **Neo Store**.
2. Abrí el portal https://kpitan022.github.io/apps/ y escaneá el QR o tocá **Abrir en F-Droid / Droid-ify**.
3. Confirmá el fingerprint SHA-256 y las apps se actualizarán automáticamente.

## Instalar YtDown en Linux (terminal, sin `sudo`)

```bash
# Instalar o actualizar a la última versión (lee apps.json, sin login ni rate-limit)
curl -fsSL https://kpitan022.github.io/apps/install/ytdown.sh | bash

# Verificar versión instalada vs última disponible
curl -fsSL https://kpitan022.github.io/apps/install/ytdown.sh | bash -s -- --check

# Desinstalar (preserva preferencias e historial)
curl -fsSL https://kpitan022.github.io/apps/install/ytdown.sh | bash -s -- --uninstall
```

## Instalar YtDown en Windows (PowerShell o Setup.exe)

- **Instalador clásico (`Setup.exe`)**: descargalo desde el portal https://kpitan022.github.io/apps/ (Inno Setup, sin admin por defecto, con actualización limpia y registro opcional de `ytdown://`).
- **Por terminal (PowerShell, sin admin)**:

```powershell
# Instalar o actualizar a la última versión (lee apps.json, valida SHA-256)
irm https://kpitan022.github.io/apps/install/ytdown.ps1 | iex

# Verificar versión instalada vs última disponible
$env:YTDOWN_ACTION='check'; irm https://kpitan022.github.io/apps/install/ytdown.ps1 | iex

# Desinstalar (preserva preferencias e historial)
$env:YTDOWN_ACTION='uninstall'; irm https://kpitan022.github.io/apps/install/ytdown.ps1 | iex
```

## Cómo funciona

- El código fuente de cada app permanece en repositorios **privados**.
- Los `.apk` y los instaladores de escritorio pesados se publican en los **GitHub Releases** de este repo (hasta 2 GB por archivo, sin inflar Git).
- El workflow `.github/workflows/publish-portal.yml` descarga los APKs activos, genera el índice F-Droid firmado (`index-v2.json` / `index-v1.jar`), construye `index.html` + `apps.json` y los despliega con **GitHub Pages**.

## Publicar una nueva versión

### Opción A: Script manual (`scripts/mirror_release.sh`)

```bash
./scripts/mirror_release.sh kpitan022/yt_down v2.1.0 yt-down-v2.1.0 --prerelease
# Actualizar catalog.yml y pushear a main
```

### Opción B: Automática desde repos privados (`sync-private-release.yml`)

Creá un **Fine-grained PAT** en GitHub con permiso mínimo **`Contents: Read`** únicamente sobre los repos privados que publican apps (`kpitan022/yt_down`, `kpitan022/movil_flet`) y guardalo como Secret:

- `APPS_RELEASE_READ_TOKEN`

Luego podés disparar `.github/workflows/sync-private-release.yml` con `workflow_dispatch` o `repository_dispatch` (`publish-app-release`).

## Seguridad

- El **Repo Keystore de F-Droid** es una llave separada de la firma de los APKs y **nunca** se commitea al repo.
- Se almacena cifrado en GitHub Secrets (`FDROID_REPO_KEYSTORE_BASE64`, `FDROID_REPO_KEYSTORE_PASS`, `FDROID_REPO_KEY_PASS`, `FDROID_REPO_KEY_ALIAS`) y debe tener respaldo offline.
