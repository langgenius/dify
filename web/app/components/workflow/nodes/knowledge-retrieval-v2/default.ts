import type { TFunction } from 'i18next'
import type { NodeDefault } from '../../types'
import type { KnowledgeRetrievalV2NodeType } from './types'
import { MetadataFilteringModeEnum } from '@/app/components/workflow/nodes/knowledge-retrieval/types'
import { BlockEnum } from '@/app/components/workflow/types'
import { genNodeMetaData } from '@/app/components/workflow/utils/gen-node-meta-data'
import { KNOWLEDGE_RETRIEVAL_V2_OUTPUT_STRUCT } from './constants'

const metaData = genNodeMetaData({
  sort: 2.05,
  type: BlockEnum.KnowledgeRetrievalV2,
})

const nodeDefault: NodeDefault<KnowledgeRetrievalV2NodeType> = {
  metaData,
  defaultValue: {
    control_space_ids: [],
    metadata_filtering_mode: MetadataFilteringModeEnum.disabled,
    query_attachment_selector: [],
    query_variable_selector: [],
    score_threshold: null,
    top_n: 10,
  },
  checkValid(payload, t: TFunction<['workflow', 'common', 'modelProvider']>) {
    let errorMessage = ''
    // Text and image are alternative query inputs: either one is enough, but not neither.
    if (!payload.query_variable_selector?.length && !payload.query_attachment_selector?.length) {
      errorMessage = t(($) => $['nodes.knowledgeRetrievalV2.queryInputRequired'], {
        ns: 'workflow',
      })
    } else if (!payload.control_space_ids?.length) {
      errorMessage = t(($) => $['errorMsg.fieldRequired'], {
        ns: 'workflow',
        field: t(($) => $['nodes.knowledgeRetrievalV2.knowledgeSpaces'], { ns: 'workflow' }),
      })
    } else if (
      payload.metadata_filtering_mode === MetadataFilteringModeEnum.automatic &&
      !payload.metadata_model_config?.provider
    ) {
      errorMessage = t(($) => $['errorMsg.fieldRequired'], {
        ns: 'workflow',
        field: t(($) => $['modelProvider.systemReasoningModel.key'], { ns: 'modelProvider' }),
      })
    }

    return { isValid: !errorMessage, errorMessage }
  },
  getOutputVars: () => KNOWLEDGE_RETRIEVAL_V2_OUTPUT_STRUCT,
}

export default nodeDefault
