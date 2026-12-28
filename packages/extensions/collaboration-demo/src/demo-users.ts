import type { Collaborator } from '@dify/web-sdk/workflow'
import { COLLABORATOR_COLORS } from '@dify/web-sdk/workflow'

export const demoUsers = {
  alex: { id: 'alex', name: 'Alex', color: COLLABORATOR_COLORS[0] },
  sam: { id: 'sam', name: 'Sam', color: COLLABORATOR_COLORS[6] },
} satisfies Record<string, Collaborator>

export type DemoUserId = keyof typeof demoUsers
