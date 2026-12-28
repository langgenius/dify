import type {
  AgentLogSourceGroupResponse,
  AgentLogSourceResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { AgentLogSourcePicker } from '../components/source-picker'

const sources = {
  webapp: {
    app_id: 'webapp-app-id',
    app_name: 'Book Translation',
    id: 'webapp:webapp-app-id',
    type: 'webapp',
  },
  workflow: {
    app_id: 'workflow-app-id',
    app_name: 'SVG Logo Design',
    id: 'workflow:workflow-app-id:workflow-id:v3:agent-node-id',
    node_id: 'agent-node-id',
    type: 'workflow',
    workflow_id: 'workflow-id',
    workflow_version: 'v3',
  },
} satisfies Record<string, AgentLogSourceResponse>

const groups: AgentLogSourceGroupResponse[] = [
  {
    label: 'Webapp',
    type: 'webapp',
    sources: [sources.webapp],
  },
  {
    label: 'Workflow',
    type: 'workflow',
    sources: [sources.workflow],
  },
]

const emptyMessage = /agentV2\.agentDetail\.logs\.filters\.source\.empty/

describe('AgentLogSourcePicker', () => {
  const commonProps = {
    variant: 'toolbar' as const,
    groups,
    isLoading: false,
    isError: false,
    onRetry: vi.fn(),
    onValueChange: vi.fn(),
  }

  it('should filter sources across groups and only show empty when no source matches', async () => {
    const user = userEvent.setup()

    render(
      <AgentLogSourcePicker
        variant="toolbar"
        value={[]}
        groups={groups}
        isLoading={false}
        isError={false}
        onRetry={vi.fn()}
        onValueChange={vi.fn()}
      />,
    )

    await user.click(
      screen.getByRole('combobox', {
        name: 'agentV2.agentDetail.logs.filters.source.label',
      }),
    )
    const searchInput = screen.getByRole('searchbox', {
      name: 'agentV2.agentDetail.logs.filters.source.searchLabel',
    })
    await user.type(searchInput, 'Book')

    expect(screen.getByRole('option', { name: /Book Translation/ })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: /SVG Logo Design/ })).not.toBeInTheDocument()
    expect(screen.queryByText(emptyMessage)).not.toBeInTheDocument()

    await user.clear(searchInput)
    await user.type(searchInput, 'Missing source')

    expect(screen.queryByRole('option')).not.toBeInTheDocument()
    expect(screen.getByText(emptyMessage)).toBeInTheDocument()
  })

  it('adds and removes sources across groups while keeping the trigger count in sync', async () => {
    const user = userEvent.setup()
    const onValueChange = vi.fn()
    function Picker() {
      const [value, setValue] = useState([sources.webapp.id])
      return (
        <AgentLogSourcePicker
          {...commonProps}
          value={value}
          onValueChange={(next, eventDetails) => {
            setValue(next)
            onValueChange(next, eventDetails)
          }}
        />
      )
    }
    render(<Picker />)
    const trigger = screen.getByRole('combobox', {
      name: 'agentV2.agentDetail.logs.filters.source.label Book Translation',
    })
    expect(trigger).toHaveTextContent('Book Translation')
    await user.click(trigger)
    expect(screen.getByRole('option', { name: /Book Translation/ })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await user.click(screen.getByRole('option', { name: /SVG Logo Design/ }))
    expect(onValueChange).toHaveBeenLastCalledWith(
      [sources.webapp.id, sources.workflow.id],
      expect.objectContaining({ reason: 'item-press' }),
    )
    expect(trigger).toHaveTextContent('common.dynamicSelect.selected:{"count":2}')
    await user.click(screen.getByRole('option', { name: /Book Translation/ }))
    expect(onValueChange).toHaveBeenLastCalledWith(
      [sources.workflow.id],
      expect.objectContaining({ reason: 'item-press' }),
    )
    expect(trigger).toHaveTextContent('SVG Logo Design')
  })

  it('preserves and lets users remove selected source ids outside the current result set', async () => {
    const user = userEvent.setup()
    const onValueChange = vi.fn()
    function Picker() {
      const [value, setValue] = useState(['missing-source'])
      return (
        <AgentLogSourcePicker
          {...commonProps}
          value={value}
          onValueChange={(next, eventDetails) => {
            setValue(next)
            onValueChange(next, eventDetails)
          }}
        />
      )
    }

    render(<Picker />)

    const trigger = screen.getByRole('combobox', {
      name: 'agentV2.agentDetail.logs.filters.source.label common.dynamicSelect.selected:{"count":1}',
    })
    expect(trigger).toHaveTextContent('common.dynamicSelect.selected:{"count":1}')
    await user.click(trigger)
    await user.click(screen.getByRole('option', { name: /Book Translation/ }))
    expect(onValueChange).toHaveBeenLastCalledWith(
      ['missing-source', sources.webapp.id],
      expect.objectContaining({ reason: 'item-press' }),
    )

    const missingOption = screen.getByRole('option', { name: 'missing-source' })
    expect(missingOption).toHaveAttribute('aria-selected', 'true')
    await user.click(missingOption)
    expect(onValueChange).toHaveBeenLastCalledWith(
      [sources.webapp.id],
      expect.objectContaining({ reason: 'item-press' }),
    )
  })

  it('announces loading and error states in SelectEmpty and keeps retry outside the listbox', async () => {
    const user = userEvent.setup()
    const onRetry = vi.fn()

    const props = { ...commonProps, value: [], onRetry }
    const { rerender } = render(<AgentLogSourcePicker {...props} />)

    await user.click(
      screen.getByRole('combobox', {
        name: 'agentV2.agentDetail.logs.filters.source.label',
      }),
    )

    rerender(<AgentLogSourcePicker {...props} groups={[]} isError />)
    const status = screen.getByRole('status')
    expect(status).toHaveTextContent('agentV2.agentDetail.logs.filters.source.loadFailed')
    const retryButton = screen.getByRole('button', { name: 'common.operation.retry' })

    expect(
      screen.getByRole('dialog', {
        name: 'agentV2.agentDetail.logs.filters.source.label',
      }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    expect(screen.queryByText(emptyMessage)).not.toBeInTheDocument()

    await user.click(retryButton)
    expect(onRetry).toHaveBeenCalledTimes(1)

    rerender(<AgentLogSourcePicker {...props} groups={[]} isLoading />)
    expect(screen.getByRole('status')).toHaveTextContent(
      'agentV2.agentDetail.logs.filters.source.loading',
    )

    rerender(<AgentLogSourcePicker {...props} />)
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.getByRole('listbox')).toBeInTheDocument()
  })
})
