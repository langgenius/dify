import type { HeaderInNormalProps } from './header-in-normal'
import type { HeaderInRestoringProps } from './header-in-restoring'
import type { HeaderInHistoryProps } from './header-in-view-history'
import { lazy, Suspense } from 'react'
import { useWorkflowMode } from '../hooks/use-workflow-mode'
import HeaderInNormal from './header-in-normal'

const HeaderInHistory = lazy(() => import('./header-in-view-history'))
const HeaderInRestoring = lazy(() => import('./header-in-restoring'))

export type HeaderProps = {
  normal?: HeaderInNormalProps
  viewHistory?: HeaderInHistoryProps
  restoring?: HeaderInRestoringProps
}
const Header = ({
  normal: normalProps,
  viewHistory: viewHistoryProps,
  restoring: restoringProps,
}: HeaderProps) => {
  const { normal, restoring, viewHistory } = useWorkflowMode()

  return (
    <div className="absolute inset-s-0 top-7 flex h-0 w-full items-center justify-between bg-mask-top2bottom-gray-50-to-transparent px-3">
      {normal && <HeaderInNormal {...normalProps} />}
      {viewHistory && (
        <Suspense fallback={null}>
          <HeaderInHistory {...viewHistoryProps} />
        </Suspense>
      )}
      {restoring && (
        <Suspense fallback={null}>
          <HeaderInRestoring {...restoringProps} />
        </Suspense>
      )}
    </div>
  )
}

export default Header
