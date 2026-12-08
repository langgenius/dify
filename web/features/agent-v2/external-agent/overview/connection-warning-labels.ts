import { useTranslation } from 'react-i18next'

export function useExternalConnectionWarningLabels() {
  const { t } = useTranslation(['agentRoster'])
  const labels: Record<string, string> = {
    input_modes_narrowed: t(($) => $['external.connection.warnings.inputModesNarrowed']),
    output_modes_narrowed: t(($) => $['external.connection.warnings.outputModesNarrowed']),
    streaming_removed: t(($) => $['external.connection.warnings.streamingRemoved']),
    auth_requirements_changed: t(($) => $['external.connection.warnings.authenticationChanged']),
    traceability_removed: t(($) => $['external.connection.warnings.traceabilityRemoved']),
    agent_info_changed: t(($) => $['external.connection.warnings.agentInfoChanged']),
    skills_changed: t(($) => $['external.connection.warnings.skillsChanged']),
  }
  return labels
}
