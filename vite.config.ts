import repositoryConfig from '@dify/tooling/repository'
import { defineConfig } from 'vite-plus'

export default defineConfig({
  ...repositoryConfig,
  // Must stay a plain string literal in the root config: `vp` reads `defaultPackage`
  // statically without executing imports or re-exports.
  defaultPackage: {
    dev: './web',
    build: './web',
    preview: './web',
  },
})
