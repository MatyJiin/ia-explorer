# Tu asistente local

Esta primera versión es una web que corre en tu iMac. El historial, los recuerdos y los artefactos por conversación viven en `data/assistant.sqlite3`; el navegador y el servidor escuchan solo en el propio computador. El texto de la conversación se envía al servicio local de Ollama para generar respuestas. El panel derecho muestra los resultados como Artifacts, con pestaña de código, descarga HTML y plantillas de portada, calculadora, panel, formulario y portafolio. Bootstrap 5.3.9 está guardado en `static/`, así las páginas no dependen de un CDN. La vista previa ejecuta JavaScript dentro de un iframe aislado y bloquea conexiones externas. Esta app aún no busca en internet ni genera imágenes o videos.

## Iniciar la web

1. Asegúrate de tener Python 3 instalado.
2. Abre Terminal y entra en esta carpeta. Por ejemplo:

   ```sh
   cd "$HOME/repositorios/SIN TITULO"
   ```

   Si la carpeta está en otra ubicación, ajusta la ruta.

3. Inicia el servidor:

   ```sh
   python3 server.py
   ```

4. Abre [http://127.0.0.1:8000](http://127.0.0.1:8000) en tu navegador.

Ollama ya está instalado en este iMac. Descargué `qwen2.5:1.5b` (986 MB) y `gemma3:1b` (806 MB) para habilitar un relevo entre dos modelos locales. En este Mac Intel corren por CPU, así que pueden responder más despacio. La versión actual de Ollama permite desactivar sus funciones en la nube; el servicio de esta sesión está iniciado con esa opción desactivada.

## Tokens y continuidad

Esta IA local no consume una cuota diaria de tokens. Tiene una ventana de contexto de 4.096 tokens por respuesta. Cuando el uso reportado por Ollama deja 200 tokens o menos, la app pide al segundo modelo un resumen breve de continuidad y le pasa el hilo para el siguiente mensaje. Los dos modelos se turnan; no se ejecutan en paralelo en este iMac. El historial íntegro permanece guardado en la base de datos y el resumen solo sirve para mantener contexto cuando cambia de modelo.

Si reinicias el computador, vuelve a iniciar Ollama en modo local y la web en dos ventanas de Terminal:

```sh
OLLAMA_NO_CLOUD=1 OLLAMA_MAX_LOADED_MODELS=1 ollama serve
```

```sh
cd "$HOME/repositorios/SIN TITULO"
python3 server.py
```

Luego abre [http://127.0.0.1:8000](http://127.0.0.1:8000). Si Ollama no está instalado en otro equipo, descárgalo desde [ollama.com/download](https://ollama.com/download) y obtén los modelos con `ollama pull qwen2.5:1.5b` y `ollama pull gemma3:1b`.

## Recuerdos y migración

Los mensajes y recuerdos no salen de la aplicación web: se guardan en SQLite. Ollama recibe el contexto localmente para generar cada respuesta. En esta versión no hay cuenta, telemetría propia ni búsqueda externa. En otro equipo, descarga ambos modelos (`ollama pull qwen2.5:1.5b` y `ollama pull gemma3:1b`) para conservar el relevo automático.

Para respaldar o migrar, detén el servidor con `Ctrl+C` y copia toda esta carpeta, incluido `data/assistant.sqlite3`, al otro computador. Instala Python y Ollama allí, instala un modelo compatible y arranca `python3 server.py`. También puedes copiar el archivo de la base de datos por separado; guarda chats y recuerdos, no el modelo. Los modelos se descargan de nuevo en el otro equipo.

No subas `data/assistant.sqlite3` a un repositorio público: contiene tus conversaciones y recuerdos.
