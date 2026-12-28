import { renderHook } from '@testing-library/react'
import {
  RerankingModeEnum as HybridSearchModeEnum,
  IndexingType as IndexMethodEnum,
} from '@/models/datasets'
import { RETRIEVE_METHOD as RetrievalSearchMethodEnum } from '@/types/app'
import { useRetrievalSetting } from '../hooks'

describe('useRetrievalSetting', () => {
  // The hook should switch between economical and qualified retrieval option sets.
  describe('Options', () => {
    it('should return semantic, full-text, and hybrid options for qualified indexing', () => {
      const { result } = renderHook(() => useRetrievalSetting(IndexMethodEnum.QUALIFIED))

      expect(result.current.options.map((option) => option.id)).toEqual([
        RetrievalSearchMethodEnum.semantic,
        RetrievalSearchMethodEnum.fullText,
        RetrievalSearchMethodEnum.hybrid,
      ])
      expect(result.current.hybridSearchModeOptions.map((option) => option.id)).toEqual([
        HybridSearchModeEnum.WeightedScore,
        HybridSearchModeEnum.RerankingModel,
      ])
    })

    it('should return only keyword search for economical indexing', () => {
      const { result } = renderHook(() => useRetrievalSetting(IndexMethodEnum.ECONOMICAL))

      expect(result.current.options.map((option) => option.id)).toEqual([
        RetrievalSearchMethodEnum.keywordSearch,
      ])
    })
  })
})
