import type { ReactNode } from 'react'
import { memo } from 'react'

export type IDatasetDetail = {
  children: ReactNode
}

const AppDetail = ({ children }: IDatasetDetail) => {
  return <>{children}</>
}

export default memo(AppDetail)
