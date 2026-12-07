import type { AgentSoulConfig } from '@dify/contracts/api/console/agent/types.gen'
import { agentSoulConfigToFormState, formStateToAgentSoulConfig } from '../conversions'
import { defaultAgentSoulConfigFormState } from '../form-state'

describe('agent harness profile conversions', () => {
  it('defaults the harness profile to standard when the soul config omits it', () => {
    const formState = agentSoulConfigToFormState({} as AgentSoulConfig)

    expect(formState.harnessProfile).toBe('standard')
  })

  it('preserves an explicit minimal harness profile through a full round trip', () => {
    const saved = formStateToAgentSoulConfig({
      formState: {
        ...defaultAgentSoulConfigFormState,
        harnessProfile: 'minimal',
      },
    })
    expect(saved.harness?.profile).toBe('minimal')

    const reloaded = agentSoulConfigToFormState(saved)
    expect(reloaded.harnessProfile).toBe('minimal')

    const next = formStateToAgentSoulConfig({ formState: reloaded })
    expect(next.harness?.profile).toBe('minimal')
  })

  it('keeps other harness fields from the base config when the profile changes', () => {
    const baseConfig = {
      harness: {
        compaction: 'auto',
        profile: 'standard',
        shell_timeout_ceiling_seconds: 120,
      },
    } satisfies AgentSoulConfig

    const saved = formStateToAgentSoulConfig({
      baseConfig,
      formState: {
        ...defaultAgentSoulConfigFormState,
        harnessProfile: 'minimal',
      },
    })

    expect(saved.harness).toMatchObject({
      compaction: 'auto',
      profile: 'minimal',
      shell_timeout_ceiling_seconds: 120,
    })
  })
})
