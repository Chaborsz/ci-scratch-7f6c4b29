# NVIDIA RAW P1

Candidato local de instalación del controlador de pantalla. Se conserva íntegra la carpeta Display.Driver y se excluyen las demás carpetas del instalador. No se modifican INF, CAT ni binarios.

## Construcción

En Windows, instala Python 3 y 7-Zip. Desde la carpeta del constructor ejecuta

```powershell
python .\build.py --input "C:\Drivers\617.42-desktop-win10-win11-64bit-international-dch-whql.exe" --output "C:\Drivers\NVIDIA_RAW_P1_617.42" --zip
```

También se acepta una carpeta ya extraída que contenga Display.Driver. Con `--audit-only` se genera únicamente el informe. El instalador EXE se verifica con Authenticode antes de extraerlo mediante 7-Zip. Puede añadirse `--expected-sha256` si dispones de un hash independiente fiable. No se ejecuta el EXE de NVIDIA.

## Validación e instalación voluntaria

Revisa Audit/summary.json, inf-directives.json, pe-imports.json y source-inventory.jsonl. El constructor rechaza la copia del controlador si faltan catálogos declarados o archivos de origen detectados. Se conservan todos los archivos de Display.Driver, incluidos posibles componentes residentes. La lectura de importaciones PE no detecta todas las dependencias dinámicas. La presencia de CAT no demuestra por sí sola la validez de sus firmas.

El script de instalación solo verifica hashes por defecto. Para solicitar instalación, ejecuta PowerShell como administrador y usa ` .\Install-RAW-P1.ps1 -Install ` desde la carpeta candidata. Se exporta antes el INF de pantalla NVIDIA instalado. PnPUtil selecciona los controladores según su clasificación de Windows. No se fuerza una versión ni se elimina ningún paquete. La exportación no garantiza restaurar todos los componentes auxiliares.

Para volver a poner a disposición de Windows los paquetes exportados, usa ` .\Restore-RAW-P1.ps1 -BackupPath "RUTA" -Restore ` como administrador. Windows puede mantener una versión de mayor prioridad. El Administrador de dispositivos ofrece la opción de revertir el controlador cuando esté disponible.

## Alcance

El paquete no incluye aplicaciones ni componentes externos a Display.Driver. La instalación directa con PnPUtil puede diferir del instalador de NVIDIA. CUDA, gráficos, suspensión, NVENC/NVDEC, audio y servicios requieren validación en el equipo real. No se garantiza cero procesos residentes ni compatibilidad WHQL tras la instalación. El ZIP y su SHA-256 son generados localmente.
