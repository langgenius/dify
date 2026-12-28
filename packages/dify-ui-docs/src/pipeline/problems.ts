import type { Nodes } from 'mdast'
import type { VFile } from 'vfile'

declare module 'vfile' {
  // oxlint-disable-next-line typescript/consistent-type-definitions -- VFile extends this interface through module augmentation.
  interface DataMap {
    _compiler?: {
      addDependency: (file: string) => void
    }
  }
}

function isProductionBuild() {
  return process.env.NODE_ENV === 'production'
}

function reportProblem(file: VFile, reason: string, node?: Nodes) {
  if (isProductionBuild()) file.fail(reason, node)
  console.warn(String(file.message(reason, node)))
}

export { reportProblem }
