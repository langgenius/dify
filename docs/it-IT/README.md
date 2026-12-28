<h1 align="center">Crea agenti IA e flussi di lavoro con Dify</h1>

<p align="center">Dify è una piattaforma open source che ti permette di collegare modelli, strumenti e i tuoi dati in un editor visuale. Pubblica la tua app sul web o richiamala tramite API.</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Prova Dify Cloud</a></strong> ·
  <strong><a href="#hosting-autonomo-con-docker-compose">Hosting autonomo con Docker</a></strong> ·
  <a href="https://docs.dify.ai/en/home">Documentazione</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="Prova Dify Cloud" width="500"></a>
</p>

<p align="center">
  <sub>
    <a href="../../README.md">English</a> ·
    <a href="../zh-TW/README.md">繁體中文</a> ·
    <a href="../zh-CN/README.md">简体中文</a> ·
    <a href="../ja-JP/README.md">日本語</a> ·
    <a href="../es-ES/README.md">Español</a> ·
    <a href="../fr-FR/README.md">Français</a> ·
    <a href="../ko-KR/README.md">한국어</a> ·
    <a href="../ar-SA/README.md">العربية</a> ·
    <a href="../tr-TR/README.md">Türkçe</a> ·
    <a href="../vi-VN/README.md">Tiếng&nbsp;Việt</a><br>
    <a href="../de-DE/README.md">Deutsch</a> ·
    <strong>Italiano</strong> ·
    <a href="../pt-BR/README.md">Português&nbsp;(Brasil)</a> ·
    <a href="../sl-SI/README.md">Slovenščina</a> ·
    <a href="../bn-BD/README.md">বাংলা</a> ·
    <a href="../hi-IN/README.md">हिन्दी</a> ·
    <a href="../id-ID/README.md">Bahasa&nbsp;Indonesia</a> ·
    <a href="../tlh/README.md">tlhIngan&nbsp;Hol</a>
  </sub>
</p>

## Guida rapida

[Crea il tuo primo flusso di lavoro](https://docs.dify.ai/en/quick-start). Trasforma un documento in post per diversi social network. Segui il tutorial su [Dify Cloud](https://cloud.dify.ai) o sul [tuo server](#hosting-autonomo-con-docker-compose).

## Cosa puoi creare con Dify

[Flussi di lavoro](#automatizza-le-attività-con-i-flussi-di-lavoro) · [Agenti](#collega-gli-agenti-agli-strumenti) · [Conoscenza e RAG](#rispondi-alle-domande-usando-i-tuoi-documenti-rag) · [Chatflow](#mantieni-il-contesto-tra-i-messaggi-della-chat) · [Modelli](#confronta-modelli-e-prompt) · [Pubblicazione](#pubblica-e-monitora-la-tua-app)

### Automatizza le attività con i flussi di lavoro

Prepara una bozza di risposta a una richiesta di assistenza. Configura il flusso per classificare la richiesta, scegliere il ramo appropriato e attendere che una persona riveda la bozza. Puoi pianificare l’avvio del flusso o attivarlo con un webhook. [Guida ai flussi di lavoro](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="Editor di flussi di lavoro con selettore dei nodi e dettagli di un’esecuzione di prova" width="520">
  </picture>
</p>

### Collega gli agenti agli strumenti

Chiedi a un agente di confrontare diverse opzioni di viaggio e salvare un resoconto. Collega competenze, server MCP o le tue API. L’agente può eseguire comandi e lavorare con i file nel proprio ambiente isolato. Usalo come app di chat o come passaggio di un flusso di lavoro. [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="Editor degli agenti con elenco degli strumenti e anteprima della chat" width="520">
  </picture>
</p>

### Rispondi alle domande usando i tuoi documenti (RAG)

Crea un assistente che risponda alle domande degli utenti in base ai tuoi manuali. Importa file o pagine web, scegli come suddividerli e indicizzarli e verifica quali passaggi vengono recuperati per una determinata domanda. [Guida alle basi di conoscenza](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="Flusso di elaborazione di file e pagine web con estrazione e suddivisione del testo" width="520">
  </picture>
</p>

### Mantieni il contesto tra i messaggi della chat

Crea un flusso di chat che ricordi i messaggi precedenti. Un cliente può chiedere informazioni su un ordine e poi domandare «Quando arriverà?» senza ripetere il numero dell’ordine. [Guida ai flussi di chat](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="Editor di flussi di chat con anteprima della conversazione in tempo reale" width="520">
  </picture>
</p>

### Confronta modelli e prompt

Prova lo stesso prompt di traduzione con modelli diversi. Usa variabili per il testo di partenza e la lingua di destinazione, poi confronta i risultati dei modelli ospitati da fornitori esterni o sui tuoi server. [Fornitori di modelli](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="Editor di prompt con variabili e anteprima di una traduzione" width="520">
  </picture>
</p>

### Pubblica e monitora la tua app

- Pubblica un’applicazione web, integra un chatbot nel tuo sito o richiama un flusso di lavoro tramite l’[API](https://docs.dify.ai/en/api-reference/guides/workflow).
- Esamina i log di esecuzione, la latenza e il consumo di token per individuare i passaggi più lenti. Traccia le richieste con [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) o [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix).

## Hosting autonomo con Docker Compose

Sono necessari almeno 2 core CPU e 4 GiB di RAM, il demone [Docker](https://docs.docker.com/get-docker/) in esecuzione, Docker Compose v2.35.0 o successivo e OpenSSL.

Per una **nuova installazione**, esegui questi comandi dalla radice del repository. Se stai effettuando un aggiornamento, conserva il file `.env` esistente e segui la [guida all’aggiornamento](../../docker/README.md#review-configuration-after-an-upgrade).

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

Imposta `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` nel file `.env` sul valore generato. Mantieni il valore predefinito di `COMPOSE_PROFILES` per i servizi inclusi. Dalla stessa directory `docker`, avvia i servizi e verificane lo stato.

```bash
docker compose up -d
docker compose ps --all
```

Quando i servizi sono pronti, apri [http://localhost/install](http://localhost/install) per completare la configurazione. Il servizio `init_permissions` viene eseguito una sola volta e dovrebbe terminare con il codice `0`.

[Configurazione di Docker](../../docker/README.md#configure-dify) · [Risoluzione dei problemi](../../docker/README.md#troubleshoot-setup-and-configuration) · [Configurazione avanzata](ADVANCED_SETUP.md) · [Esecuzione dal codice sorgente](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

Esegui Dify Community Edition sulla tua infrastruttura con Docker Compose. Per SSO, controllo degli accessi in base ai ruoli e assistenza dedicata, consulta [Dify Enterprise](https://dify.ai/dify-enterprise).

## Community e assistenza

Fai domande e condividi le tue applicazioni su [GitHub Discussions](https://github.com/langgenius/dify/discussions) o su [Discord](https://discord.gg/FngNHpbcY7). Segnala i bug riproducibili su [GitHub Issues](https://github.com/langgenius/dify/issues).

Prova [Dify Cloud](https://cloud.dify.ai) senza dover gestire un server. [Confronta i piani](https://dify.ai/pricing) o [contatta l’assistenza di Dify Cloud](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support).

[Note di rilascio](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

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

## Come contribuire

Leggi la [guida ai contributi](../../CONTRIBUTING.md) e consulta le [issue adatte a chi inizia](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22). Per aggiungere o aggiornare una traduzione, consulta la [guida all’internazionalizzazione](../../web/i18n/README.md).

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Collaboratori di Dify" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## Sicurezza

Segnala le vulnerabilità in privato tramite GitHub Security Advisories. Segui la nostra [politica di sicurezza](../../SECURITY.md) e non divulgare i dettagli in issue, discussioni o pull request pubbliche.

## Licenza

La [Dify Open Source License](../../LICENSE) si basa sulla licenza Apache 2.0 e include condizioni aggiuntive.
