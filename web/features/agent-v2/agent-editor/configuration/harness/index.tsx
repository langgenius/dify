'use client'

import type { AgentHarnessProfile } from '@dify/contracts/api/console/agent/types.gen'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import {
  useHarnessProfile,
  useSetHarnessProfile,
} from '@/features/agent-v2/agent-composer/store-modules/harness'
import { useAgentOrchestrateReadOnly } from '../read-only-context'

const harnessProfiles: readonly AgentHarnessProfile[] = ['standard', 'minimal']

export function AgentHarnessField() {
  const { t } = useTranslation(['agentV2'])
  const readOnly = useAgentOrchestrateReadOnly()
  const profile = useHarnessProfile()
  const setProfile = useSetHarnessProfile()
  const labelId = useId()

  return (
    <Fieldset className="grid gap-1 py-3">
      <FieldsetLegend
        id={labelId}
        className="w-fit py-1 system-sm-semibold-uppercase! text-text-secondary"
      >
        {t(($) => $['agentDetail.configure.harness.label'])}
      </FieldsetLegend>
      <SegmentedControl<AgentHarnessProfile>
        aria-labelledby={labelId}
        value={profile}
        disabled={readOnly}
        onValueChange={(next) => setProfile(next)}
      >
        {harnessProfiles.map((item) => (
          <SegmentedControlItem<AgentHarnessProfile> key={item} value={item} disabled={readOnly}>
            {t(($) => $[`agentDetail.configure.harness.profile.${item}`])}
          </SegmentedControlItem>
        ))}
      </SegmentedControl>
      {profile === 'minimal' && (
        <p className="flex items-center gap-1 system-xs-regular text-text-warning">
          <span aria-hidden className="i-ri-alert-fill size-3.5 text-text-warning-secondary" />
          {t(($) => $['agentDetail.configure.harness.frontierWarning'])}
        </p>
      )}
    </Fieldset>
  )
}
