import type { TFunction } from 'i18next'
import type { CommonNodeType, NodeDefault } from '../../types'
import { BlockEnum } from '@/app/components/workflow/types'
import { genNodeMetaData } from '@/app/components/workflow/utils/gen-node-meta-data'

const metaData = genNodeMetaData({
  sort: 0.05,
  type: BlockEnum.StartPlaceholder,
  isRequired: false,
  isSingleton: true,
  isTypeFixed: true,
  helpLinkUri: 'start',
})

const nodeDefault: NodeDefault<CommonNodeType> = {
  metaData,
  defaultValue: {
    title: 'Workflow start',
    desc: '',
  },
  checkValid(_payload, t: TFunction<['workflow']>) {
    return {
      isValid: false,
      errorMessage: t(($) => $['nodes.startPlaceholder.validationRequired'], { ns: 'workflow' }),
    }
  },
}

export default nodeDefault
