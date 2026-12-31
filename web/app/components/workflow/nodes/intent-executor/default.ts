import type { NodeDefault } from '@/app/components/workflow/types'
import type { IntentExecutorNodeType } from './types'
import { BlockClassification } from '@/app/components/workflow/block-selector/types'
import { BlockEnum } from '@/app/components/workflow/types'
import { genNodeMetaData } from '@/app/components/workflow/utils/gen-node-meta-data'

const metaData = genNodeMetaData({
  classification: BlockClassification.Default,
  sort: 2,
  type: BlockEnum.IntentExecutor,
  author: 'Dify',
  isTypeFixed: true,
})

const intentExecutorDefault: NodeDefault<IntentExecutorNodeType> = {
  metaData,
  defaultValue: {
    tool_calls_selector: null,
    use_enclosing_toolset: true,
    tools: [],
    execution_mode: 'execute',
    decisions_selector: null,
    rejection_reason_template: 'Tool execution was rejected by user.',
    error_policy: 'return_to_model',
    max_output_chars: 16000,
    auto_append_context: true,
  },
  checkValid() {
    return { isValid: true, errorMessage: '' }
  },
}

export default intentExecutorDefault
