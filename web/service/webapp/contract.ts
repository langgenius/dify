import { contract as generatedWebAppContract } from '@dify/contracts/api/web/orpc.gen'
import { webAppSsoContract } from '@dify/contracts/sso'

export const webAppContract = {
  ...generatedWebAppContract,
  enterprise: {
    sso: webAppSsoContract,
  },
}
