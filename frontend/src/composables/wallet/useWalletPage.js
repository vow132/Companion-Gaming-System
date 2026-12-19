import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useAfterSalesStore } from '@/stores/afterSales'
import { useChatStore } from '@/stores/chat'
import { useOrdersStore } from '@/stores/orders'
import { useWalletStore } from '@/stores/wallet'
import { useWithdrawalSettingsStore } from '@/stores/withdrawalSettings'
import { attachPageDomain } from '@/composables/shared/pageDomains'
import { useWalletLedger } from './useWalletLedger'
import { useInviteRecovery } from './useInviteRecovery'
import { useDeliveredClaims } from './useDeliveredClaims'
import { useWalletRecharge } from './useWalletRecharge'
import { useWalletDeposit } from './useWalletDeposit'
import { useWalletAfterSaleGuard } from './useWalletAfterSaleGuard'
import { useBossWalletInsights } from './useBossWalletInsights'
import { useWalletWithdrawal } from './useWalletWithdrawal'
import { useWalletLifecycle } from './useWalletLifecycle'

/** Compose WalletView business domains synchronously during Vue setup. */
export function useWalletPage() {
  const route = useRoute()
  const router = useRouter()
  const walletStore = useWalletStore()
  const authStore = useAuthStore()
  const ordersStore = useOrdersStore()
  const afterSalesStore = useAfterSalesStore()
  const chatStore = useChatStore()
  const withdrawalSettings = useWithdrawalSettingsStore()
  const context = { route, router, walletStore, authStore, ordersStore, afterSalesStore, chatStore, withdrawalSettings }
  attachPageDomain(context, useWalletLedger(context))
  attachPageDomain(context, useInviteRecovery(context))
  attachPageDomain(context, useDeliveredClaims(context))
  attachPageDomain(context, useWalletRecharge(context))
  attachPageDomain(context, useWalletDeposit(context))
  attachPageDomain(context, useWalletAfterSaleGuard(context))
  attachPageDomain(context, useBossWalletInsights(context))
  attachPageDomain(context, useWalletWithdrawal(context))
  attachPageDomain(context, useWalletLifecycle(context))
  context.installWalletRechargeEffects()
  context.installWalletLifecycleEffects()
  return context
}
