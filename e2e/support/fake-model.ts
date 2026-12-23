import type { ConsoleClient } from './api/console-client.ts'
import { LLMock } from '@copilotkit/aimock'
import { bootstrapMarketplacePlugins } from './marketplace-plugins.ts'

/**
 * A scripted OpenAI-compatible model for deterministic scenarios.
 *
 * The mock runs in the Cucumber process; the model plugin reaches it from the plugin daemon
 * container through `host.docker.internal`, which maps to the host gateway. The mock therefore
 * listens on every interface by default, not only on loopback.
 *
 * The fake model is a custom model of the OpenAI-API-compatible provider with an E2E-only name, so
 * no provider credential, model credential or load-balancing setting of the workspace can route
 * its requests elsewhere, and none of them is changed.
 */
const fakeModelPort = Number(process.env.E2E_FAKE_MODEL_PORT || 4010)
export const fakeModelListenHost = process.env.E2E_FAKE_MODEL_HOST || '0.0.0.0'
export const fakeModelHostForPlugins =
  process.env.E2E_FAKE_MODEL_PLUGIN_HOST || 'host.docker.internal'
const fakeModelPluginId = 'langgenius/openai_api_compatible'

export const fakeModel = {
  provider: 'langgenius/openai_api_compatible/openai_api_compatible',
  name: 'e2e-fake-model',
} as const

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

const params = { provider: fakeModel.provider }
const fakeModelRef = { model: fakeModel.name, model_type: 'llm' } as const

const fakeModelExists = async (client: ConsoleClient) => {
  const { data } = await client.workspaces.current.modelProviders.byProvider.models.get({ params })
  return data.some((model) => model.model === fakeModel.name)
}

/** Deleting a custom model keeps its credentials, so they are deleted as well. */
const deleteFakeModel = async (client: ConsoleClient) => {
  const credentials = client.workspaces.current.modelProviders.byProvider.models.credentials
  const { available_credentials: fakeCredentials } = await credentials.get({
    params,
    query: fakeModelRef,
  })
  for (const { credential_id } of fakeCredentials ?? [])
    await credentials.delete({ params, query: { ...fakeModelRef, credential_id } })
  if (!(await fakeModelExists(client))) return
  await client.workspaces.current.modelProviders.byProvider.models.delete({
    params,
    query: fakeModelRef,
  })
}

/**
 * Makes the fake model the workspace default LLM and returns a cleanup that restores the
 * previous default models of every type (none included), deletes the fake model and clears the
 * scenario's scripted replies.
 */
export const useFakeModel = async (
  client: ConsoleClient,
  endpointURL = `http://${fakeModelHostForPlugins}:${fakeModelPort}/v1`,
) => {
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

  // A fake default left by an interrupted run is not the workspace's own setting; dropping it
  // here also clears it in the write below, so cleanup never restores a deleted model.
  const previousDefaultModels = (await readDefaultModels(client)).filter(
    (setting) => setting.provider !== fakeModel.provider || setting.model !== fakeModel.name,
  )
  // Saved defaults may name models that are no longer active, which cannot be saved again.
  // Writing the unchanged set first proves cleanup can restore it before anything is changed.
  try {
    await writeDefaultModels(client, previousDefaultModels)
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error)
    throw new Error(
      `The workspace default models cannot be restored after the scenario, so the fake model was not set up: ${reason}`,
    )
  }

  const restore = async () => {
    server.clearFixtures()
    addFallbackReply(server)
    const errors: unknown[] = []
    await writeDefaultModels(client, previousDefaultModels).catch((error) => errors.push(error))
    // Remove the fake model even when the defaults could not be restored.
    await deleteFakeModel(client).catch((error) => errors.push(error))
    if (errors.length > 0) throw new AggregateError(errors, 'Restoring the fake model failed.')
  }

  try {
    // A fake model left by an interrupted run belongs to the suite; start from a fresh one.
    await deleteFakeModel(client)
    await client.workspaces.current.modelProviders.byProvider.models.credentials.post({
      params,
      body: {
        ...fakeModelRef,
        name: 'E2E fake model',
        credentials: {
          endpoint_url: endpointURL,
          mode: 'chat',
          context_size: '4096',
          // Advertise tool calling so a request's `tools` reach the mock; the
          // fixture still answers with plain text, so existing scenarios are
          // unaffected, and Agent harness scenarios can assert the tool surface.
          function_calling_type: 'tool_call',
        },
      },
    })
    // New chat apps take the workspace default model.
    await writeDefaultModels(client, [
      ...previousDefaultModels.filter((setting) => setting.model_type !== 'llm'),
      { ...fakeModelRef, provider: fakeModel.provider },
    ])
  } catch (error) {
    await restore().catch(() => undefined)
    throw error
  }

  return { server, restore }
}
