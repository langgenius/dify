import type { RerankingModeEnum as HybridSearchModeEnum } from '@/models/datasets'
import type { RETRIEVE_METHOD as RetrievalSearchMethodEnum } from '@/types/app'

export type Option = {
  id: RetrievalSearchMethodEnum
  iconClassName: string
  title: React.ReactNode
  description: string
  effectColor?: string
  showEffectColor?: boolean
}

export type HybridSearchModeOption = {
  id: HybridSearchModeEnum
  title: string
  description: string
}
