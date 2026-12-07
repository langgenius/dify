import type { FC, ReactNode } from 'react'
import { memo } from 'react'

export type IDatasetDetail = {
  children: ReactNode
}

const AppDetail: FC<IDatasetDetail> = ({ children }) => {
  return <>{children}</>
}

export default memo(AppDetail)
