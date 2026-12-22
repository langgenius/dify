import type { ReactNode } from 'react'

export const TriggerType = {
  UserInput: 'user_input',
  Schedule: 'schedule',
  Webhook: 'webhook',
  Plugin: 'plugin',
  All: 'all',
} as const

export type TriggerType = (typeof TriggerType)[keyof typeof TriggerType]

export type TriggerOption = {
  id: string
  type: TriggerType
  name: string
  icon: ReactNode
  nodeId?: string
  relatedNodeIds?: string[]
  enabled: boolean
}

export type TestRunOptions = {
  userInput?: TriggerOption
  triggers: TriggerOption[]
  runAll?: TriggerOption
}

export type TestRunMenuRef = {
  toggle: () => void
}
