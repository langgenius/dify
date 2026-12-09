import type { ModelUsageSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'

export type SelectedModel = Pick<ModelUsageSummaryResponse, 'provider' | 'model' | 'model_type'>
