import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaCorner,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'

const runs = [
  {
    id: 'run_8421',
    workflow: 'Customer support bot',
    trigger: 'Webhook',
    model: 'gpt-4.1-mini',
    tokens: '1,420',
    latency: '1.14s',
    status: 'Succeeded',
  },
  {
    id: 'run_8420',
    workflow: 'Order lookup',
    trigger: 'API',
    model: 'claude-3-7-sonnet',
    tokens: '2,890',
    latency: '1.86s',
    status: 'Succeeded',
  },
  {
    id: 'run_8419',
    workflow: 'Nightly knowledge sync',
    trigger: 'Schedule',
    model: 'text-embedding-3-large',
    tokens: '18,240',
    latency: '4.32s',
    status: 'Succeeded',
  },
  {
    id: 'run_8418',
    workflow: 'Ticket triage',
    trigger: 'Webhook',
    model: 'gpt-4.1-mini',
    tokens: '960',
    latency: '0.82s',
    status: 'Failed',
  },
  {
    id: 'run_8417',
    workflow: 'Release notes draft',
    trigger: 'Manual',
    model: 'claude-3-7-sonnet',
    tokens: '4,115',
    latency: '2.49s',
    status: 'Succeeded',
  },
  {
    id: 'run_8416',
    workflow: 'Refund eligibility check',
    trigger: 'API',
    model: 'gpt-4.1',
    tokens: '1,735',
    latency: '1.37s',
    status: 'Succeeded',
  },
  {
    id: 'run_8415',
    workflow: 'Product FAQ retrieval',
    trigger: 'API',
    model: 'gpt-4.1-mini',
    tokens: '1,180',
    latency: '0.94s',
    status: 'Succeeded',
  },
  {
    id: 'run_8414',
    workflow: 'Invoice parser',
    trigger: 'Webhook',
    model: 'gemini-2.5-flash',
    tokens: '3,050',
    latency: '1.63s',
    status: 'Succeeded',
  },
] as const

export function ScrollAreaBothAxesDemo() {
  return (
    <ScrollArea className="h-56 w-full max-w-md rounded-xl">
      <ScrollAreaViewport
        role="region"
        aria-label="Workflow run logs"
        className="border-[0.5px] border-components-panel-border bg-components-panel-bg"
      >
        <ScrollAreaContent className="pe-3 pb-3">
          <table className="w-max border-collapse text-start">
            <thead>
              <tr className="border-b border-divider-subtle text-text-tertiary">
                <th scope="col" className="px-3 py-2 text-start system-xs-medium whitespace-nowrap">
                  Run
                </th>
                <th scope="col" className="px-3 py-2 text-start system-xs-medium whitespace-nowrap">
                  Workflow
                </th>
                <th scope="col" className="px-3 py-2 text-start system-xs-medium whitespace-nowrap">
                  Trigger
                </th>
                <th scope="col" className="px-3 py-2 text-start system-xs-medium whitespace-nowrap">
                  Model
                </th>
                <th scope="col" className="px-3 py-2 text-end system-xs-medium whitespace-nowrap">
                  Tokens
                </th>
                <th scope="col" className="px-3 py-2 text-end system-xs-medium whitespace-nowrap">
                  Latency
                </th>
                <th scope="col" className="px-3 py-2 text-start system-xs-medium whitespace-nowrap">
                  Status
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-divider-subtle">
              {runs.map((run) => (
                <tr key={run.id} className="text-text-secondary">
                  <td className="px-3 py-2 font-mono system-xs-regular whitespace-nowrap text-text-tertiary">
                    {run.id}
                  </td>
                  <td className="px-3 py-2 system-sm-medium whitespace-nowrap text-text-primary">
                    {run.workflow}
                  </td>
                  <td className="px-3 py-2 system-sm-regular whitespace-nowrap">{run.trigger}</td>
                  <td className="px-3 py-2 font-mono system-xs-regular whitespace-nowrap">
                    {run.model}
                  </td>
                  <td className="px-3 py-2 text-end system-sm-regular whitespace-nowrap tabular-nums">
                    {run.tokens}
                  </td>
                  <td className="px-3 py-2 text-end system-sm-regular whitespace-nowrap tabular-nums">
                    {run.latency}
                  </td>
                  <td className="px-3 py-2 system-sm-regular whitespace-nowrap">{run.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollAreaContent>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar>
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
      <ScrollAreaScrollbar orientation="horizontal">
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
      <ScrollAreaCorner />
    </ScrollArea>
  )
}
