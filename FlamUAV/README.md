# FlamUAV · GUI de inspección

Interfaz para revisar un vuelo (vídeo + telemetría DJI `.SRT`) sobre un mapa oficial de referencia.
De momento **no está conectada a los scripts del pipeline** (`scripts/src`): lee el vídeo y el SRT por su cuenta.

## Instalación y arranque

```bash
pip install -r requirements.txt
python main.py          # o doble clic en run.bat (sin ventana de consola)
```

Requiere Python 3.10+ (probado con PySide6 6.12, OpenCV 5.0, Python 3.13).

## Qué hace

| Zona | Función |
|---|---|
| **Barra lateral** | Carpeta de trabajo (detecta vídeos y SRT hasta 2 niveles y empareja vídeo/SRT), vídeo, SRT, carpeta de salida, mapa base, apariencia y recursos. |
| **Mapa** | Teselas de la ortofoto PNOA del IGN (por defecto), satélite Esri, mapa base IGN, CARTO u OSM. Dibuja la trayectoria completa, la parte ya recorrida, el dron con su rumbo, inicio/fin y las marcas A/B. Clic en la trayectoria = saltar a ese instante. |
| **Línea de tiempo** | Perfil de altura, cabezal, marcas A/B y la franja entre ellas. Clic o arrastre para moverse. |
| **Transporte** | Tiempo exacto (`mm:ss.mmm`, `h:mm:ss`, segundos o `f1234` para un fotograma), número de fotograma, paso a paso, velocidad 0.1×–16×. |
| **Inspector** | Fotograma actual en sus etapas: *Crudo, Reescalado, Gris, CLAHE, Bordes, ORB* o todas a la vez, con dimensiones, estadísticas, tiempos y parámetros editables. Doble clic = ventana a resolución real con zoom y valor de píxel. Debajo, toda la telemetría del SRT en ese instante. |
| **Comparar A/B** | Dos instantes lado a lado: imagen de la etapa elegida, telemetría y diferencias (Δt, distancia, rumbo A→B, recorrido, velocidad media, Δaltura, Δrumbo). Cada lado se ajusta al fotograma con ◀ ▶ o escribiendo el tiempo. |
| **Recursos** | Núcleos de CPU (hilos de OpenCV + afinidad del proceso), prioridad baja y resolución máxima de la vista previa. Uso de CPU/RAM en vivo. |

## Pipeline (scripts del TFM sin terminal)

Botón **Pipeline** (cabecera), **Abrir pipeline de scripts** (barra lateral) o tecla **P**.

- Ejecuta los 13 scripts de `scripts/src` **sin modificarlos**: la app arma la línea de comandos y la lanza
  con la carpeta `TFM` como directorio de trabajo, igual que desde la terminal.
- Cada paso tiene su formulario con todos los argumentos del script, la vista del comando exacto
  (copiable) y botones para rellenar desde la ventana principal: vídeo y SRT cargados, marcas A/B como
  t0/t1 de *Extraer fotogramas*, el fotograma actual como `--debug_frame_id`, el GPS actual como semilla.
- **Ejecutar este paso** o **Ejecutar marcados** (en orden, se para en el primer error). Antes de lanzar
  comprueba que existen los archivos de entrada.
- Consola con la salida en vivo (incluida la barra de tqdm) y barra de progreso. **Detener** cancela.
- Los procesos usan los núcleos y la prioridad elegidos en *Recursos*.
- **Comprobar dependencias** mira si el Python elegido tiene pandas, pyproj, rasterio, tqdm, srt…
  e **Instalar las que faltan** las instala con pip.
- Los valores de cada formulario se recuerdan entre sesiones.

Al terminar *Localizar*, el CSV de estimaciones se carga solo en la ventana principal (también se puede
elegir a mano en *Estimaciones*):

- **Mapa**: cada estimación coloreada por error (verde < 10 m, amarillo < 30 m, rojo ≥ 30 m, × = fallo),
  línea discontinua GT → estimación del instante actual y leyenda con aciertos y error mediano.
- **Línea de tiempo**: franja inferior con los fotogramas procesados y su color.
- **Inspector**: tarjeta *Localización* con estado, error, inliers, candidato elegido, tiempo, la tesela
  elegida y los 5 primeros candidatos del top-K (doble clic = resolución real).

## Atajos

| Tecla | Acción |
|---|---|
| Espacio | Reproducir / pausa |
| ← / → | Fotograma anterior / siguiente |
| Mayús + ← / → | −1 s / +1 s |
| Inicio / Fin | Principio / final |
| A / B | Fijar marca A / B en el instante actual |
| 1 / 2 | Ir a A / B |
| C | Abrir el comparador |
| F | Seguir al dron en el mapa |
| P | Abrir el pipeline |
| Ctrl+B | Mostrar / ocultar la barra lateral |
| Ctrl+O | Abrir vídeo |

## Estructura

```
FlamUAV/
├── main.py              arranque
├── run.bat              lanzador para Windows
├── requirements.txt
└── flamuav/
    ├── app.py           ventana principal y sincronización del tiempo
    ├── sidebar.py       fuentes, mapa base, apariencia, recursos
    ├── map_view.py      lienzo de mapa con teselas y trayectoria
    ├── timeline.py      línea de tiempo con perfil de altura
    ├── inspector.py     etapas de imagen, telemetría y visor ampliado
    ├── compare.py       ventana de comparación A/B
    ├── pipeline.py      ventana Pipeline: formularios, ejecución y consola
    ├── pipeline_spec.py argumentos de cada script (lo único que hay que tocar si cambia un script)
    ├── results.py       lectura de estimaciones y top-K, UTM → lat/lon
    ├── assets/          icono de la aplicación (.png / .ico)
    ├── telemetry.py     lector del .SRT de DJI y magnitudes derivadas
    ├── video.py         decodificación en hilo aparte (la última petición gana)
    ├── processing.py    etapas de preprocesado
    ├── resources.py     límites de CPU y prioridad
    ├── theme.py         estilo Apple, modo día/noche/sistema
    ├── icons.py         iconos vectoriales
    └── widgets.py       controles reutilizables
```

## Notas

- Las teselas se guardan en caché en disco (600 MB máx.), así que las zonas ya vistas funcionan sin conexión.
- En vídeos 4K a 60 fps la reproducción a 1× puede saltarse fotogramas si el equipo no decodifica a tiempo; el paso fotograma a fotograma siempre es exacto.
- Los ajustes (rutas, tema, mapa, núcleos, tamaño de ventana) se recuerdan entre sesiones.
