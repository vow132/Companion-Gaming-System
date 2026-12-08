import { useRouter } from 'vue-router'
import { useAfterSalesStore } from '@/stores/afterSales'
import { useAuthStore } from '@/stores/auth'
import { useBlacklistStore } from '@/stores/blacklist'
import { useChatStore } from '@/stores/chat'
import { useOrdersStore } from '@/stores/orders'
import { useSiteStore } from '@/stores/site'
import { attachPageDomain } from '@/composables/shared/pageDomains'
import { useOrderDetailState } from './useOrderDetailState'
import { useOrderAcceptance } from './useOrderAcceptance'
import { useOrderMedia } from './useOrderMedia'
import { useOrderSettlement } from './useOrderSettlement'
import { useOrderBlacklist } from './useOrderBlacklist'
import { useOrderDelivery } from './useOrderDelivery'
import { useOrderCancellation } from './useOrderCancellation'
import { useOrderCommunication } from './useOrderCommunication'
import { useOrderAfterSales } from './useOrderAfterSales'
import { useOrderReviews } from './useOrderReviews'
import { useOrderDetailLifecycle } from './useOrderDetailLifecycle'
import { useOrderDetailNavigation } from './useOrderDetailNavigation'

/** Compose OrderDetail business domains synchronously during Vue setup. */
export function useOrderDetailPage(props) {
  const router = useRouter()
  const authStore = useAuthStore()
  const chatStore = useChatStore()
  const ordersStore = useOrdersStore()
  const afterSalesStore = useAfterSalesStore()
  const blacklistStore = useBlacklistStore()
  const siteStore = useSiteStore()
  const context = { router, authStore, chatStore, ordersStore, afterSalesStore, blacklistStore, siteStore, props }
  attachPageDomain(context, useOrderDetailState(context))
  attachPageDomain(context, useOrderAcceptance(context))
  attachPageDomain(context, useOrderMedia(context))
  attachPageDomain(context, useOrderSettlement(context))
  attachPageDomain(context, useOrderBlacklist(context))
  attachPageDomain(context, useOrderDelivery(context))
  attachPageDomain(context, useOrderCancellation(context))
  attachPageDomain(context, useOrderCommunication(context))
  attachPageDomain(context, useOrderAfterSales(context))
  attachPageDomain(context, useOrderReviews(context))
  attachPageDomain(context, useOrderDetailLifecycle(context))
  attachPageDomain(context, useOrderDetailNavigation(context))
  context.installOrderSettlementEffects()
  context.installOrderDetailLifecycleEffects()
  return context
}
