# D1-Psystem

Editor local y gratuito de escenas para videos documentales. Incluye edición de escenas, importación de audio/SRT, imágenes y MP4 por escena, exportación de TXT para Flow y renderizado con FFmpeg. La interfaz está en español.

## Instalar

1. Descarga el ZIP del proyecto y descomprímelo.
2. Instala Python 3.11 o posterior y FFmpeg. En Windows, agrega ambos al `PATH`.
3. En Windows abre `start_windows.bat`. En Linux/macOS ejecuta `./start_linux_mac.sh`.
4. Abre `http://127.0.0.1:8787`. La primera ejecución instala Pillow con `pip` si hace falta.

Si el puerto 8787 está ocupado, cierra la otra instalación o inicia manualmente con `python -m d1_psystem.server --port 8788`.

## Crear un video

Pega un título y tu guion. Selecciona el número de escenas o usa Automático. Puedes abrir el ejemplo breve sin audio, cargar tu propia narración y corregir cada escena. Un SRT de esa narración permite ajustar mejor los tiempos. Descarga el TXT para Flow, crea las imágenes `D1_001.png`, `D1_002.png`, etc., e impórtalas juntas. También puedes cargar imágenes y clips MP4 individuales, y exportar el video con FFmpeg.

La segmentación y los tiempos sin SRT son aproximados. Las ilustraciones automáticas están orientadas a meteorología y granizo; para otros temas, usa imágenes propias o los prompts mejorados.

## Mejorar los prompts con Gemini (opcional)

1. Crea una clave personal en [Google AI Studio](https://aistudio.google.com/apikey).
2. Abre un proyecto y la sección **Mejorar prompts con API**. Pega la clave y deja `gemini-2.5-flash` o escribe un modelo disponible en tu cuenta.
3. Pulsa **Mejorar pendientes / reanudar** para procesar escenas sin mejora, **Mejorar todas de nuevo** para sustituir las anteriores, o **Regenerar escena** para una sola.
4. Revisa el TXT y las imágenes resultantes: la IA puede equivocarse en hechos y detalles visuales.

La clave se transmite del navegador a este servidor local y de allí a la API de Google; no se escribe en los proyectos, ni en el ZIP, ni en el repositorio. Los lotes tienen hasta ocho escenas y guardan el progreso. La petición envía el título, las escenas elegidas y el contexto inmediato, sin enviar el guion completo. La API puede tener límite gratuito o costo según el modelo, la cuenta y el plan; el programa sin API sigue funcionando.

No incluyas claves en capturas, guiones, archivos de ejemplo o commits. `user_data/` queda excluido del repositorio y contiene tus proyectos, imágenes, videos y audios.

## Publicar y colaborar

El código se distribuye bajo la licencia MIT (archivo `LICENSE`). El repositorio no incluye los audios, imágenes y pruebas multimedia del documental original. Los ejemplos de código y el ejemplo breve son autocontenidos. Para ejecutar las pruebas: `python -m unittest discover -s tests -v` desde la carpeta del proyecto.
