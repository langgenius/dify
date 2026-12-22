import { consoleRouterContract as generatedConsoleRouterContract } from '@dify/contracts/api/console/router.gen'
import { contract as enterpriseAppDeployContract } from '@dify/contracts/enterprise-app-deploy/orpc.gen'
import { consoleSsoContract } from './sso.ts'

export const consoleRouterContract = {
  ...generatedConsoleRouterContract,
  enterprise: {
    ...generatedConsoleRouterContract.enterprise,
    // The generated console SSO routes take no input, so they cannot send the invite token.
    consoleSso: consoleSsoContract,
    appDeploy: enterpriseAppDeployContract,
  },
}
