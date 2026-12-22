import { defineConfig } from 'vite-plus'
import { contracts } from './vite.ts'

export default defineConfig({ plugins: [contracts()] })
