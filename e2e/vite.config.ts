import { contracts } from '@dify/contracts/vite'
import { defineConfig } from 'vite-plus'

export default defineConfig({
  plugins: [contracts()],
  test: {},
})
