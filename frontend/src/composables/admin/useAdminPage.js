import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useAfterSalesStore } from '@/stores/afterSales'
import { useAdminUsersStore } from '@/stores/adminUsers'
import { useOrdersStore } from '@/stores/orders'
import { useGamesStore } from '@/stores/games'
import { useServiceFeeStore } from '@/stores/serviceFee'
import { useWalletStore } from '@/stores/wallet'
import { useWithdrawalPayoutStore } from '@/stores/withdrawalPayout'
import { attachPageDomain } from '@/composables/shared/pageDomains'
import { useAdminNavigation } from './useAdminNavigation'
import { useAdminFeedback } from './useAdminFeedback'
import { useAdminOrders } from './useAdminOrders'
import { useAdminWithdrawals } from './useAdminWithdrawals'
import { useAdminPayoutBatches } from './useAdminPayoutBatches'
import { useAdminAfterSales } from './useAdminAfterSales'
import { useAdminWalletAdjustments } from './useAdminWalletAdjustments'
import { useAdminPublishing } from './useAdminPublishing'
import { useAdminGames } from './useAdminGames'

/** Compose AdminView business domains synchronously during Vue setup. */
export function useAdminPage() {
  const route = useRoute()
  const router = useRouter()
  const authStore = useAuthStore()
  const gamesStore = useGamesStore()
  const serviceFeeStore = useServiceFeeStore()
  const ordersStore = useOrdersStore()
  const walletStore = useWalletStore()
  const adminUsers = useAdminUsersStore()
  const afterSalesStore = useAfterSalesStore()
  const withdrawalPayoutStore = useWithdrawalPayoutStore()
  const context = { route, router, authStore, gamesStore, serviceFeeStore, ordersStore, walletStore, adminUsers, afterSalesStore, withdrawalPayoutStore }
  attachPageDomain(context, useAdminNavigation(context))
  attachPageDomain(context, useAdminFeedback(context))
  attachPageDomain(context, useAdminOrders(context))
  attachPageDomain(context, useAdminWithdrawals(context))
  attachPageDomain(context, useAdminPayoutBatches(context))
  attachPageDomain(context, useAdminAfterSales(context))
  attachPageDomain(context, useAdminWalletAdjustments(context))
  attachPageDomain(context, useAdminPublishing(context))
  attachPageDomain(context, useAdminGames(context))
  context.installAdminNavigationEffects()
  return context
}
