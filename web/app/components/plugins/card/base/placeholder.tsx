import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import CardFrame from './frame'
import Title from './title'

type Props = {
  className?: string
  loadingFileName?: string
}

const Placeholder = ({ className, loadingFileName }: Props) => {
  return (
    <CardFrame className={className}>
      <div className="p-4 pb-3">
        <div className="flex">
          <Skeleton className="size-10 rounded-[10px]" />
          <div className="ms-3 w-0 grow">
            <div className="flex h-5 items-center">
              {loadingFileName ? (
                <Title title={loadingFileName} />
              ) : (
                <SkeletonText className="w-2/5 system-md-semibold" />
              )}
            </div>
            <SkeletonText className="mt-0.5 w-1/3 system-xs-regular" />
          </div>
        </div>
        <div className="mt-3">
          <SkeletonText className="w-full system-xs-regular" />
          <SkeletonText className="w-2/3 system-xs-regular" />
        </div>
      </div>
    </CardFrame>
  )
}

export default Placeholder
