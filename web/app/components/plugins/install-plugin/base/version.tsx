'use client'
import type { VersionProps } from '../../types'
import { Badge } from '@langgenius/dify-ui/badge'
import { memo } from 'react'

const Version = ({ hasInstalled, installedVersion, toInstallVersion }: VersionProps) => {
  return (
    <>
      {!hasInstalled ? (
        <Badge className="mx-1">{toInstallVersion}</Badge>
      ) : (
        <>
          <Badge className="mx-1" tone="warning">
            {`${installedVersion} -> ${toInstallVersion}`}
          </Badge>
          {/* <div className='flex px-0.5 justify-center items-center gap-0.5'>
              <div className='text-text-warning system-xs-medium'>Used in 3 apps</div>
              <RiInformation2Line className='w-4 h-4 text-text-tertiary' />
            </div> */}
        </>
      )}
    </>
  )
}
export default memo(Version)
