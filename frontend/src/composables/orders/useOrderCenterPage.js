import { useRoute, useRouter } from 'vue-router'
import { useChatStore } from '@/stores/chat'
import { useAuthStore } from '@/stores/auth'
import { useAfterSalesStore } from '@/stores/afterSales'
import { useOrdersStore } from '@/stores/orders'
import { useSiteStore } from '@/stores/site'
import { attachPageDomain } from '@/composables/shared/pageDomains'
import { useOrderCenterQuery } from './useOrderCenterQuery'
import { useOrderCenterData } from './useOrderCenterData'
import { useOrderCenterCards } from './useOrderCenterCards'
import { useOrderCenterActions } from './useOrderCenterActions'
import { useOrderCenterLifecycle } from './useOrderCenterLifecycle'

/** Compose OrderList business domains synchronously during Vue setup. */
export function useOrderCenterPage() {
  const route = useRoute()
  const router = useRouter()
  const chatStore = useChatStore()
  const authStore = useAuthStore()
  const ordersStore = useOrdersStore()
  const afterSalesStore = useAfterSalesStore()
  const siteStore = useSiteStore()
  const context = { route, router, chatStore, authStore, ordersStore, afterSalesStore, siteStore }
  attachPageDomain(context, useOrderCenterQuery(context))
  attachPageDomain(context, useOrderCenterData(context))
  attachPageDomain(context, useOrderCenterCards(context))
  attachPageDomain(context, useOrderCenterActions(context))
  attachPageDomain(context, useOrderCenterLifecycle(context))
  context.installOrderCenterQueryEffects()
  context.installOrderCenterLifecycleEffects()
  return context
}
