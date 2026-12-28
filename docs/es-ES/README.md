<h1 align="center">Crea agentes de IA y flujos de trabajo con Dify</h1>

<p align="center">Dify es una plataforma de código abierto para conectar modelos, herramientas y tus propios datos en un editor visual. Publica tu aplicación en la web o invócala mediante una API.</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Prueba Dify Cloud</a></strong> ·
  <strong><a href="#alojamiento-propio-con-docker-compose">Alojamiento propio con Docker</a></strong> ·
  <a href="https://docs.dify.ai/en/home">Documentación</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="Prueba Dify Cloud" width="500"></a>
</p>

<p align="center">
  <sub>
    <a href="../../README.md">English</a> ·
    <a href="../zh-TW/README.md">繁體中文</a> ·
    <a href="../zh-CN/README.md">简体中文</a> ·
    <a href="../ja-JP/README.md">日本語</a> ·
    <strong>Español</strong> ·
    <a href="../fr-FR/README.md">Français</a> ·
    <a href="../ko-KR/README.md">한국어</a> ·
    <a href="../ar-SA/README.md">العربية</a> ·
    <a href="../tr-TR/README.md">Türkçe</a> ·
    <a href="../vi-VN/README.md">Tiếng&nbsp;Việt</a><br>
    <a href="../de-DE/README.md">Deutsch</a> ·
    <a href="../it-IT/README.md">Italiano</a> ·
    <a href="../pt-BR/README.md">Português&nbsp;(Brasil)</a> ·
    <a href="../sl-SI/README.md">Slovenščina</a> ·
    <a href="../bn-BD/README.md">বাংলা</a> ·
    <a href="../hi-IN/README.md">हिन्दी</a> ·
    <a href="../id-ID/README.md">Bahasa&nbsp;Indonesia</a> ·
    <a href="../tlh/README.md">tlhIngan&nbsp;Hol</a>
  </sub>
</p>

## Inicio rápido

[Crea tu primer flujo de trabajo](https://docs.dify.ai/en/quick-start). Convierte un documento en publicaciones para distintas redes sociales. Sigue el tutorial en [Dify Cloud](https://cloud.dify.ai) o en [tu propio servidor](#alojamiento-propio-con-docker-compose).

## Qué puedes crear con Dify

[Flujos de trabajo](#automatiza-tareas-con-flujos-de-trabajo) · [Agentes](#conecta-agentes-a-herramientas) · [Conocimiento y RAG](#responde-a-preguntas-a-partir-de-tus-documentos-rag) · [Chatflows](#mantén-el-contexto-entre-mensajes-del-chat) · [Modelos](#compara-modelos-y-prompts) · [Publicación](#publica-y-supervisa-tu-aplicación)

### Automatiza tareas con flujos de trabajo

Genera un borrador de respuesta a una solicitud de soporte. Configura el flujo para que clasifique la solicitud, elija la rama adecuada y espere a que una persona revise el borrador. Puedes programar el inicio del flujo o activarlo con un webhook. [Guía de flujos de trabajo](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="Editor de flujos de trabajo con selector de nodos y detalles de una ejecución de prueba" width="520">
  </picture>
</p>

### Conecta agentes a herramientas

Pide a un agente que compare opciones de viaje y guarde un informe. Conecta habilidades, servidores MCP o tus propias API. El agente puede ejecutar comandos y trabajar con archivos en su entorno aislado. Úsalo como aplicación de chat o como paso de un flujo de trabajo. [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="Editor de agentes con una lista de herramientas y una vista previa del chat" width="520">
  </picture>
</p>

### Responde a preguntas a partir de tus documentos (RAG)

Crea un asistente de soporte que responda a partir de tus manuales. Importa archivos o páginas web, elige cómo dividir e indexar el contenido y comprueba qué fragmentos recupera el asistente ante una pregunta. [Guía de bases de conocimiento](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="Flujo de procesamiento de archivos y páginas web con extracción y división del texto en fragmentos" width="520">
  </picture>
</p>

### Mantén el contexto entre mensajes del chat

Crea un flujo de chat que recuerde los mensajes anteriores. Un cliente puede consultar un pedido y luego preguntar «¿Cuándo llegará?» sin repetir el número de pedido. [Guía de flujos de chat](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="Editor de flujos de chat con vista previa de la conversación en tiempo real" width="520">
  </picture>
</p>

### Compara modelos y prompts

Prueba el mismo prompt de traducción con distintos modelos. Usa variables para el texto de origen y el idioma de destino y compara los resultados de modelos alojados por proveedores o en tus propios servidores. [Proveedores de modelos](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="Editor de prompts con variables y vista previa de una traducción" width="520">
  </picture>
</p>

### Publica y supervisa tu aplicación

- Publica una aplicación web, integra un chatbot en tu sitio o invoca un flujo de trabajo mediante la [API](https://docs.dify.ai/en/api-reference/guides/workflow).
- Revisa los registros de ejecución, la latencia y el consumo de tokens para detectar los pasos más lentos. Sigue el recorrido de las solicitudes con [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) o [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix).

## Alojamiento propio con Docker Compose

Necesitas al menos 2 núcleos de CPU y 4 GiB de RAM, el demonio de [Docker](https://docs.docker.com/get-docker/) en ejecución, Docker Compose v2.35.0 o posterior y OpenSSL.

Para una **instalación nueva**, ejecuta estos comandos desde la raíz del repositorio. Si vas a actualizar una instalación existente, conserva el archivo `.env` y sigue la [guía de actualización](../../docker/README.md#review-configuration-after-an-upgrade).

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

Asigna el valor generado a `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` en el archivo `.env`. Conserva el valor predeterminado de `COMPOSE_PROFILES` para los servicios incluidos. Desde el mismo directorio `docker`, inicia los servicios y comprueba su estado.

```bash
docker compose up -d
docker compose ps --all
```

Cuando los servicios estén listos, abre [http://localhost/install](http://localhost/install) para completar la configuración. El servicio `init_permissions` se ejecuta una sola vez y debe terminar con el código `0`.

[Configuración de Docker](../../docker/README.md#configure-dify) · [Solución de problemas](../../docker/README.md#troubleshoot-setup-and-configuration) · [Configuración avanzada](ADVANCED_SETUP.md) · [Ejecución desde el código fuente](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

Ejecuta Dify Community Edition en tu propia infraestructura con Docker Compose. Si necesitas SSO, control de acceso por roles y soporte dedicado, consulta [Dify Enterprise](https://dify.ai/dify-enterprise).

## Comunidad y soporte

Haz preguntas y comparte tus aplicaciones en [GitHub Discussions](https://github.com/langgenius/dify/discussions) o en [Discord](https://discord.gg/FngNHpbcY7). Informa de errores reproducibles en [GitHub Issues](https://github.com/langgenius/dify/issues).

Prueba [Dify Cloud](https://cloud.dify.ai) sin tener que administrar un servidor. [Compara los planes](https://dify.ai/pricing) o [contacta con el equipo de soporte de Dify Cloud](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support).

[Notas de la versión](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

<p align="center">
  <a href="https://www.star-history.com/langgenius/dify">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/badge?repo=langgenius/dify&amp;type=rank&amp;theme=dark">
      <img src="https://api.star-history.com/badge?repo=langgenius/dify&amp;type=rank" alt="Star History Rank" width="162" height="48">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://discord.gg/FngNHpbcY7" title="Discord · Dify"><img src="https://img.shields.io/badge/%20-5865F2?logo=discord&amp;logoColor=white" alt="Discord" width="40" height="32"></a>&nbsp;&nbsp;
  <a href="https://reddit.com/r/difyai" title="Reddit · r/difyai"><img src="https://img.shields.io/badge/%20-D93A00?logo=reddit&amp;logoColor=white" alt="Reddit" width="40" height="32"></a>&nbsp;&nbsp;
  <a href="https://x.com/dify_ai" title="X · @dify_ai"><img src="https://img.shields.io/badge/%20-18181B?logo=x&amp;logoColor=white" alt="X" width="40" height="32"></a>&nbsp;&nbsp;
  <a href="https://www.linkedin.com/company/langgenius/" title="LinkedIn · LangGenius"><img src="https://custom-icon-badges.demolab.com/badge/%20-0A66C2?logo=linkedin-white&amp;logoColor=fff" alt="LinkedIn" width="40" height="32"></a>
</p>

## Cómo contribuir

Lee la [guía de contribución](CONTRIBUTING.md) y consulta las [incidencias para principiantes](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22). Para añadir o actualizar una traducción, consulta la [guía de internacionalización](../../web/i18n/README.md).

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Colaboradores de Dify" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## Seguridad

Informa de las vulnerabilidades en privado a través de GitHub Security Advisories. Sigue nuestra [política de seguridad](../../SECURITY.md) y evita divulgar detalles en incidencias, debates o pull requests públicos.

## Licencia

La [licencia de código abierto de Dify](../../LICENSE) se basa en Apache 2.0 e incluye condiciones adicionales.
