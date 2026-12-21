import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useChatStore } from '@/stores/chat'
import { useNotificationsStore } from '@/stores/notifications'
import { useOrdersStore } from '@/stores/orders'
import { useSiteStore } from '@/stores/site'
import { attachPageDomain } from '@/composables/shared/pageDomains'
import { useHallCards } from './useHallCards'
import { useHallRecentClaims } from './useHallRecentClaims'
import { useHallDigest } from './useHallDigest'
import { useHallSynchronization } from './useHallSynchronization'
import { useHallPreferences } from './useHallPreferences'

/** Compose OrderHallView business domains synchronously during Vue setup. */
export function useOrderHallPage() {
  const router = useRouter()
  const authStore = useAuthStore()
  const chatStore = useChatStore()
  const notificationsStore = useNotificationsStore()
  const ordersStore = useOrdersStore()
  const siteStore = useSiteStore()
  const context = { router, authStore, chatStore, notificationsStore, ordersStore, siteStore }
  attachPageDomain(context, useHallPreferences(context))
  attachPageDomain(context, useHallCards(context))
  attachPageDomain(context, useHallRecentClaims(context))
  attachPageDomain(context, useHallDigest(context))
  attachPageDomain(context, useHallSynchronization(context))
  context.installHallSynchronizationEffects()
  return context
}
