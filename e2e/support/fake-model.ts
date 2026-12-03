import type { ConsoleClient } from './api/console-client.ts'
import { LLMock } from '@copilotkit/aimock'
import { bootstrapMarketplacePlugins } from './marketplace-plugins.ts'

/**
 * A scripted OpenAI-compatible model for deterministic scenarios.
 *
 * The mock runs in the Cucumber process; the OpenAI model plugin reaches it from the plugin
 * daemon container through `host.docker.internal`, which maps to the host gateway. The mock
 * therefore listens on every interface by default, not only on loopback.
 */
const fakeModelPort = Number(process.env.E2E_FAKE_MODEL_PORT || 4010)
const fakeModelListenHost = process.env.E2E_FAKE_MODEL_HOST || '0.0.0.0'
const fakeModelHostForPlugins = process.env.E2E_FAKE_MODEL_PLUGIN_HOST || 'host.docker.internal'
const fakeModelCredentialName = 'E2E fake model'
const fakeModelPluginId = 'langgenius/openai'

export const fakeModel = { provider: 'langgenius/openai/openai', name: 'gpt-5-nano' } as const

let mock: LLMock | undefined

/** Unscripted prompts, such as the provider's credential check, get a neutral reply. */
const addFallbackReply = (server: LLMock) =>
  server.addFixture({ match: {}, response: { content: 'ok' } })

export const getFakeModelServer = async () => {
  if (!mock) {
    mock = new LLMock({ host: fakeModelListenHost, port: fakeModelPort, logLevel: 'warn' })
    addFallbackReply(mock)
    await mock.start()
  }
  return mock
}

export const stopFakeModelServer = async () => {
  await mock?.stop()
  mock = undefined
}

const findProvider = async (client: ConsoleClient) => {
  const { data } = await client.workspaces.current.modelProviders.get({
    query: { model_type: 'llm' },
  })
  return data.find((item) => item.provider === fakeModel.provider)
}

const findFakeCredentialId = async (client: ConsoleClient) =>
  (await findProvider(client))?.custom_configuration.available_credentials?.find(
    (credential) => credential.credential_name === fakeModelCredentialName,
  )?.credential_id

const defaultModelTypes = [
  'llm',
  'moderation',
  'rerank',
  'speech2text',
  'text-embedding',
  'tts',
] as const

type DefaultModelSetting = {
  model: string
  model_type: (typeof defaultModelTypes)[number]
  provider: string
}

/** Saving defaults replaces the whole set, so callers always read and write every model type. */
const readDefaultModels = async (client: ConsoleClient): Promise<DefaultModelSetting[]> => {
  const settings = await Promise.all(
    defaultModelTypes.map(async (modelType) => {
      const { data } = await client.workspaces.current.defaultModel.get({
        query: { model_type: modelType },
      })
      return data
        ? { model: data.model, model_type: modelType, provider: data.provider.provider }
        : undefined
    }),
  )
  return settings.filter((setting) => setting !== undefined)
}

const writeDefaultModels = (client: ConsoleClient, settings: DefaultModelSetting[]) =>
  client.workspaces.current.defaultModel.post({ body: { model_settings: settings } })

/**
 * Points the workspace default LLM at the mock and returns a cleanup that restores the
 * workspace: the previous default models of every type (none included), active credential and
 * preferred provider type are put back, the fake credential is deleted, and the scenario's
 * scripted replies are cleared.
 */
export const useFakeModel = async (client: ConsoleClient) => {
  const server = await getFakeModelServer()
  const installed = await bootstrapMarketplacePlugins(
    { consoleClient: client, dryRun: false, resources: new Map() },
    {
      defaultPluginIds: [fakeModelPluginId],
      pluginIdsEnv: 'E2E_FAKE_MODEL_PLUGIN_IDS',
      title: 'Fake model plugin',
    },
  )
  if (installed.status === 'blocked') throw new Error(`Fake model plugin: ${installed.reason}`)

  const params = { provider: fakeModel.provider }
  const provider = await findProvider(client)
  const previousDefaultModels = await readDefaultModels(client)
  const staleCredentialId = await findFakeCredentialId(client)
  const previousCredentialId = provider?.custom_configuration.current_credential_id
  const previous = {
    credentialId: previousCredentialId === staleCredentialId ? undefined : previousCredentialId,
    preferredProviderType: provider?.preferred_provider_type,
  }

  const restore = async () => {
    server.clearFixtures()
    addFallbackReply(server)
    if (previous.credentialId) {
      await client.workspaces.current.modelProviders.byProvider.credentials.switch.post({
        params,
        body: { credential_id: previous.credentialId },
      })
    }
    if (previous.preferredProviderType) {
      await client.workspaces.current.modelProviders.byProvider.preferredProviderType.post({
        params,
        body: { preferred_provider_type: previous.preferredProviderType },
      })
    }
    await writeDefaultModels(client, previousDefaultModels)
    const fakeCredentialId = await findFakeCredentialId(client)
    if (fakeCredentialId) {
      await client.workspaces.current.modelProviders.byProvider.credentials.delete({
        params,
        body: { credential_id: fakeCredentialId },
      })
    }
  }

  try {
    const credentials = {
      openai_api_key: 'e2e-fake-model',
      openai_api_base: `http://${fakeModelHostForPlugins}:${fakeModelPort}/v1`,
    }
    if (staleCredentialId) {
      await client.workspaces.current.modelProviders.byProvider.credentials.put({
        params,
        body: { credential_id: staleCredentialId, credentials, name: fakeModelCredentialName },
      })
    } else {
      await client.workspaces.current.modelProviders.byProvider.credentials.post({
        params,
        body: { credentials, name: fakeModelCredentialName },
      })
    }
    // Creating a credential keeps an existing active one, so select the fake one explicitly.
    const fakeCredentialId = staleCredentialId ?? (await findFakeCredentialId(client))
    if (!fakeCredentialId) throw new Error('The fake model credential was not saved.')
    await client.workspaces.current.modelProviders.byProvider.credentials.switch.post({
      params,
      body: { credential_id: fakeCredentialId },
    })
    await client.workspaces.current.modelProviders.byProvider.preferredProviderType.post({
      params,
      body: { preferred_provider_type: 'custom' },
    })
    // New chat apps take the workspace default model.
    await writeDefaultModels(client, [
      ...previousDefaultModels.filter((setting) => setting.model_type !== 'llm'),
      { model: fakeModel.name, model_type: 'llm', provider: fakeModel.provider },
    ])
  } catch (error) {
    await restore().catch(() => undefined)
    throw error
  }

  return { server, restore }
}
