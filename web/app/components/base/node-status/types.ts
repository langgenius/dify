export const NodeStatusEnum = {
  warning: 'warning',
  error: 'error',
} as const

export type NodeStatusEnum = (typeof NodeStatusEnum)[keyof typeof NodeStatusEnum]
