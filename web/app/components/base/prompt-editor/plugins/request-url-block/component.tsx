import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { useSelectOrDelete } from '../../hooks'
import { DELETE_REQUEST_URL_BLOCK_COMMAND } from './commands'

type RequestURLBlockComponentProps = {
  nodeKey: string
}

const RequestURLBlockComponent: FC<RequestURLBlockComponentProps> = ({ nodeKey }) => {
  const { t } = useTranslation(['common'])
  const [ref, isSelected] = useSelectOrDelete(nodeKey, DELETE_REQUEST_URL_BLOCK_COMMAND)

  return (
    <div
      className={cn(
        'group/wrap relative mx-0.5 flex h-4.5 items-center rounded-[5px] border border-components-panel-border-subtle bg-components-badge-white-to-dark px-1 select-none hover:border-[#7839ee]',
        isSelected && 'border-[#7839ee]! hover:border-[#7839ee]!',
      )}
      ref={ref}
    >
      <span
        aria-hidden="true"
        className="me-0.5 i-ri-global-line size-3.5 text-util-colors-violet-violet-600"
      />
      <div className="system-xs-medium text-util-colors-violet-violet-600">
        {t(($) => $['promptEditor.requestURL.item.title'], { ns: 'common' })}
      </div>
    </div>
  )
}

export default RequestURLBlockComponent
