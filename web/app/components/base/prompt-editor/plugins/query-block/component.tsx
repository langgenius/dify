import { useTranslation } from 'react-i18next'
import { useSelectOrDelete } from '../../hooks'
import { DELETE_QUERY_BLOCK_COMMAND } from './commands'

type QueryBlockComponentProps = {
  nodeKey: string
}

const QueryBlockComponent = ({ nodeKey }: QueryBlockComponentProps) => {
  const { t } = useTranslation(['common'])
  const [ref, isSelected] = useSelectOrDelete<HTMLSpanElement>(
    nodeKey,
    DELETE_QUERY_BLOCK_COMMAND,
    {
      notifyOnRangeDelete: true,
    },
  )

  return (
    <span
      className={`inline-flex h-5 items-center rounded-[5px] border border-transparent bg-[#FFF6ED] ps-1 pe-0.5 hover:bg-[#FFEAD5] ${isSelected && 'border-[#FD853A]!'} `}
      ref={ref}
    >
      <span
        aria-hidden
        className="me-1 i-custom-vender-solid-users-user-edit-02 h-3.5 w-3.5 text-[#FD853A]"
      />
      <span className="text-xs font-medium text-[#EC4A0A] opacity-60">{'{{'}</span>
      <span className="text-xs font-medium text-[#EC4A0A]">
        {t(($) => $['promptEditor.query.item.title'], { ns: 'common' })}
      </span>
      <span className="text-xs font-medium text-[#EC4A0A] opacity-60">{'}}'}</span>
    </span>
  )
}

export default QueryBlockComponent
