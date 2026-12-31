import type { KnowledgeModelUsageSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'

export type SelectedModel = Pick<
  KnowledgeModelUsageSummaryResponse,
  'provider' | 'model' | 'model_type'
>
