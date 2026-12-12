import type { AgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useAtomValue } from 'jotai'
import { formStateToAgentSoulConfig } from '@/features/agent-v2/agent-composer/conversions'
import { defaultAgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { AgentComposerProvider } from '@/features/agent-v2/agent-composer/provider'
import { agentComposerDraftAtom } from '@/features/agent-v2/agent-composer/store'
import { AgentHarnessField } from '..'
import { AgentOrchestrateReadOnlyContext } from '../../read-only-context'

const standardOption = 'agentV2.agentDetail.configure.harness.profile.standard'
const minimalOption = 'agentV2.agentDetail.configure.harness.profile.minimal'
const frontierWarning = 'agentV2.agentDetail.configure.harness.frontierWarning'

function HarnessSnapshotProbe() {
  const draft = useAtomValue(agentComposerDraftAtom)
  const harness = formStateToAgentSoulConfig({ formState: draft }).harness

  return <pre aria-label="harness snapshot">{JSON.stringify(harness)}</pre>
}

function renderField({
  initialDraft = defaultAgentSoulConfigFormState,
  readOnly = false,
}: {
  initialDraft?: AgentSoulConfigFormState
  readOnly?: boolean
} = {}) {
  return render(
    <AgentComposerProvider initialDraft={initialDraft}>
      <AgentOrchestrateReadOnlyContext value={readOnly}>
        <AgentHarnessField />
        <HarnessSnapshotProbe />
      </AgentOrchestrateReadOnlyContext>
    </AgentComposerProvider>,
  )
}

describe('AgentHarnessField', () => {
  it('selects the standard profile by default and hides the frontier warning', () => {
    renderField()

    expect(
      screen.getByRole('radiogroup', { name: 'agentV2.agentDetail.configure.harness.label' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: standardOption })).toBeChecked()
    expect(screen.getByRole('radio', { name: minimalOption })).not.toBeChecked()
    expect(screen.queryByText(frontierWarning)).not.toBeInTheDocument()
    expect(screen.getByLabelText('harness snapshot')).toHaveTextContent('"profile":"standard"')
  })

  it('commits the minimal profile to composer state and shows the frontier warning', async () => {
    const user = userEvent.setup()
    renderField()

    await user.click(screen.getByRole('radio', { name: minimalOption }))

    expect(screen.getByRole('radio', { name: minimalOption })).toBeChecked()
    expect(screen.getByText(frontierWarning)).toBeInTheDocument()
    expect(screen.getByLabelText('harness snapshot')).toHaveTextContent('"profile":"minimal"')
  })

  it('shows the frontier warning only while the minimal profile is selected', async () => {
    const user = userEvent.setup()
    renderField({
      initialDraft: { ...defaultAgentSoulConfigFormState, harnessProfile: 'minimal' },
    })

    expect(screen.getByRole('radio', { name: minimalOption })).toBeChecked()
    expect(screen.getByText(frontierWarning)).toBeInTheDocument()

    await user.click(screen.getByRole('radio', { name: standardOption }))

    expect(screen.getByRole('radio', { name: standardOption })).toBeChecked()
    expect(screen.queryByText(frontierWarning)).not.toBeInTheDocument()
    expect(screen.getByLabelText('harness snapshot')).toHaveTextContent('"profile":"standard"')
  })

  it('disables the profile controls in read-only mode', () => {
    renderField({
      initialDraft: { ...defaultAgentSoulConfigFormState, harnessProfile: 'minimal' },
      readOnly: true,
    })

    expect(screen.getByRole('radio', { name: standardOption })).toBeDisabled()
    expect(screen.getByRole('radio', { name: minimalOption })).toBeDisabled()
    // The warning still reflects the saved minimal profile while read-only.
    expect(screen.getByText(frontierWarning)).toBeInTheDocument()
  })
})
