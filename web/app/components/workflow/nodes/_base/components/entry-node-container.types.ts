export const StartNodeTypeEnum = {
  Start: 'start',
  Trigger: 'trigger',
} as const

export type StartNodeTypeEnum = (typeof StartNodeTypeEnum)[keyof typeof StartNodeTypeEnum]
