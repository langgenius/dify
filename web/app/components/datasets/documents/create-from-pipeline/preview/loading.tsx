import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'
import { MarkdownSkeleton } from '@/app/components/base/markdown'

function Lines() {
  return Array.from({ length: 24 }, (_, index) => (
    <SkeletonText key={index} className={index % 6 === 5 ? 'w-3/5' : 'w-full'} />
  ))
}

type LoadingProps = {
  isMarkdown?: boolean
}

const Loading = ({ isMarkdown = false }: LoadingProps) => {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className="grow overflow-hidden px-6 py-5 body-md-regular"
    >
      {isMarkdown ? (
        <MarkdownSkeleton>
          <Lines />
        </MarkdownSkeleton>
      ) : (
        <Lines />
      )}
    </div>
  )
}

export default Loading
