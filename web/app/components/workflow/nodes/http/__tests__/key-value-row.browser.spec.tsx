import type { ReactFlowInstance } from 'reactflow'
import type { HttpNodeType } from '../types'
import ReactFlow, { ReactFlowProvider, useNodes, useReactFlow } from 'reactflow'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { EditorResourceScope } from '@/app/components/workflow/editor-resource/provider'
import { createHooksStore, HooksStoreContext } from '@/app/components/workflow/hooks-store/store'
import { createWorkflowStore, WorkflowContext } from '@/app/components/workflow/store/workflow'
import { BlockEnum } from '@/app/components/workflow/types'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { consoleQuery } from '@/service/console'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import Panel from '../panel'
import { AuthorizationType, BodyType, Method } from '../types'

async function setupHttpPanel(overrides: Partial<HttpNodeType> = {}) {
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  seedModelProviderQueries(queryClient)
  seedToolProviders(queryClient, {
    builtInTools: [],
    customTools: [],
    workflowTools: [],
    mcpTools: [],
  })
  queryClient.setQueryData(consoleQuery.spec.schemaDefinitions.get.queryKey(), [])
  const data: HttpNodeType = {
    title: 'HTTP Request',
    desc: '',
    type: BlockEnum.HttpRequest,
    variables: [],
    method: Method.get,
    url: 'https://api.example.com',
    authorization: { type: AuthorizationType.none },
    headers: '',
    params: '',
    body: { type: BodyType.none, data: [] },
    timeout: { connect: 5, read: 10, write: 15 },
    ssl_verify: true,
    ...overrides,
  }
  const store = createWorkflowStore({})
  store.setState({ nodesDefaultConfigs: { [BlockEnum.HttpRequest]: data } })
  const hooks = createHooksStore({ doSyncWorkflowDraft: async () => {} })
  let flow!: ReactFlowInstance<HttpNodeType>
  function LivePanel() {
    flow = useReactFlow<HttpNodeType>()
    const node = useNodes<HttpNodeType>().find((item) => item.id === 'http-node')
    return node ? (
      <Panel
        id={node.id}
        data={node.data}
        panelProps={{
          getInputVars: () => [],
          toVarInputs: () => [],
          runInputData: {},
          setRunInputData: () => {},
          runResult: null,
        }}
      />
    ) : null
  }
  const screen = await render(
    <QueryProvider>
      <EditorResourceScope resource={{ kind: 'snippet', snippetId: 'http-test' }}>
        <WorkflowContext value={store}>
          <HooksStoreContext value={hooks}>
            <EventEmitterContextProvider>
              <ReactFlowProvider>
                <ReactFlow defaultNodes={[createNode({ id: 'http-node', data })]} />
                <LivePanel />
              </ReactFlowProvider>
            </EventEmitterContextProvider>
          </HooksStoreContext>
        </WorkflowContext>
      </EditorResourceScope>
    </QueryProvider>,
  )
  return { screen, getNode: () => flow.getNode('http-node')! }
}

it.each([
  { field: 'headers', keyIndex: 1, valueIndex: 2, key: 'x-token', value: 'abc123' },
  { field: 'params', keyIndex: 3, valueIndex: 4, key: 'page', value: '12345' },
  { field: BodyType.formData, keyIndex: 5, valueIndex: 6, key: 'name', value: 'Alice' },
  { field: BodyType.xWwwFormUrlencoded, keyIndex: 5, valueIndex: 6, key: 'count', value: '123' },
] as const)(
  'keeps the $field row focused and saves the complete value while typing',
  async ({ field, keyIndex, valueIndex, key, value }) => {
    const { screen, getNode } = await setupHttpPanel({ method: Method.post })
    const isBody = field === BodyType.formData || field === BodyType.xWwwFormUrlencoded
    if (isBody) await screen.getByRole('radio', { name: field, exact: true }).click()
    const keyInput = screen.getByRole('textbox').nth(keyIndex)
    const valueInput = screen.getByRole('textbox').nth(valueIndex)
    await keyInput.click()
    await userEvent.keyboard(key)
    await expect.element(keyInput).toHaveTextContent(key)
    await valueInput.click()
    await expect.element(valueInput).toHaveFocus()
    await userEvent.keyboard(value[0]!)
    if (isBody) {
      await expect
        .poll(() => getNode().data.body.data)
        .toMatchObject([
          { key, value: value[0]! },
          { key: '', value: '' },
        ])
    }
    await expect.element(valueInput).toHaveFocus()
    await userEvent.keyboard(value.slice(1))
    await expect.element(valueInput).toHaveTextContent(value)
    await expect.element(valueInput).toHaveFocus()
    await expect.element(keyInput).toHaveTextContent(key)
    if (isBody) {
      await expect
        .poll(() => getNode().data.body.data)
        .toMatchObject([
          { key, value, type: 'text' },
          { key: '', value: '', type: 'text' },
        ])
    } else {
      await expect.poll(() => getNode().data[field]).toBe(`${key}:${value}`)
    }
  },
)

it('appends a new row when keyboard Tab focus enters a prefilled last-row value editor', async () => {
  const { screen } = await setupHttpPanel({ headers: 'x-token:abc123' })
  await expect.poll(() => screen.getByRole('textbox').elements().length).toBe(5)

  const headerKeyInput = screen.getByRole('textbox').nth(1)
  const headerValueInput = screen.getByRole('textbox').nth(2)
  await headerKeyInput.click()
  await userEvent.tab()

  await expect.element(headerValueInput).toHaveFocus()
  await expect.poll(() => screen.getByRole('textbox').elements().length).toBe(7)
})
