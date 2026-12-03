import type { ConsoleClient } from './api/console-client.ts'
import { LLMock } from '@copilotkit/aimock'
import { bootstrapMarketplacePlugins } from './marketplace-plugins.ts'

/**
 * A scripted OpenAI-compatible model for deterministic scenarios.
 *
 * The mock runs in the Cucumber process; the OpenAI model plugin reaches it from the plugin
 * daemon container through `host.docker.internal`. Scenarios script replies per user message.
 */
const fakeModelPort = Number(process.env.E2E_FAKE_MODEL_PORT || 4010)
const fakeModelHostForPlugins = process.env.E2E_FAKE_MODEL_PLUGIN_HOST || 'host.docker.internal'
const fakeModelCredentialName = 'E2E fake model'
const fakeModelPluginId = 'langgenius/openai'

export const fakeModel = { provider: 'langgenius/openai/openai', name: 'gpt-5-nano' } as const

let mock: LLMock | undefined
let providerReady: Promise<void> | undefined

export const getFakeModelServer = async () => {
  if (!mock) {
    mock = new LLMock({ host: '127.0.0.1', port: fakeModelPort, logLevel: 'warn' })
    // Unscripted prompts, such as the provider's credential check, get a neutral reply.
    // Scenarios prepend their own fixtures so they take precedence over this one.
    mock.addFixture({ match: {}, response: { content: 'ok' } })
    await mock.start()
  }
  return mock
}

export const stopFakeModelServer = async () => {
  await mock?.stop()
  mock = undefined
  providerReady = undefined
}

const configureFakeModelProvider = async (client: ConsoleClient) => {
  const installed = await bootstrapMarketplacePlugins(
    { consoleClient: client, dryRun: false, resources: new Map() },
    {
      defaultPluginIds: [fakeModelPluginId],
      pluginIdsEnv: 'E2E_FAKE_MODEL_PLUGIN_IDS',
      title: 'Fake model plugin',
    },
  )
  if (installed.status === 'blocked') throw new Error(`Fake model plugin: ${installed.reason}`)

  const credentials = {
    openai_api_key: 'e2e-fake-model',
    openai_api_base: `http://${fakeModelHostForPlugins}:${fakeModelPort}/v1`,
  }
  const { data } = await client.workspaces.current.modelProviders.get({
    query: { model_type: 'llm' },
  })
  const existing = data
    .find((item) => item.provider === fakeModel.provider)
    ?.custom_configuration.available_credentials?.find(
      (credential) => credential.credential_name === fakeModelCredentialName,
    )
  const params = { provider: fakeModel.provider }
  if (existing) {
    await client.workspaces.current.modelProviders.byProvider.credentials.put({
      params,
      body: { credential_id: existing.credential_id, credentials, name: fakeModelCredentialName },
    })
    await client.workspaces.current.modelProviders.byProvider.credentials.switch.post({
      params,
      body: { credential_id: existing.credential_id },
    })
  } else {
    await client.workspaces.current.modelProviders.byProvider.credentials.post({
      params,
      body: { credentials, name: fakeModelCredentialName },
    })
  }
  await client.workspaces.current.modelProviders.byProvider.preferredProviderType.post({
    params,
    body: { preferred_provider_type: 'custom' },
  })
  // New chat apps take the workspace default model.
  await client.workspaces.current.defaultModel.post({
    body: {
      model_settings: [{ model_type: 'llm', provider: fakeModel.provider, model: fakeModel.name }],
    },
  })
}

/** Starts the mock and points the workspace default LLM at it, once per run. */
export const ensureFakeModel = async (client: ConsoleClient) => {
  const server = await getFakeModelServer()
  providerReady ??= configureFakeModelProvider(client).catch((error: unknown) => {
    providerReady = undefined
    throw error
  })
  await providerReady
  return server
}
