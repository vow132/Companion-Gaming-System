import { computed, onMounted, reactive, ref } from 'vue'
import api from '@/utils/api'
import { GAME_CATEGORIES, HALL_PAGE_SIZE, hallRequestFilters, normalizeHallPreferences, readHallPreferences, saveHallPreferences } from '@/utils/hallPreferences'

/** Filters have their own state; a visit to my orders cannot overwrite them. */
export function useHallPreferences(context) {
  const hallPreferences = reactive(readHallPreferences(context.authStore.user?.id))
  const appliedHallPreferences = ref(normalizeHallPreferences(hallPreferences))
  const hallPage = ref(1)
  const hallFilterError = ref('')
  const hallGames = ref([])
  const hallRequestOptions = computed(() => ({ page: hallPage.value, pageSize: HALL_PAGE_SIZE, slim: true,
    hallFilters: hallRequestFilters(appliedHallPreferences.value) }))
  async function applyHallPreferences() {
    hallFilterError.value = ''
    const p = normalizeHallPreferences(hallPreferences)
    if (p.priceMin !== '' && p.priceMax !== '' && Number(p.priceMin) > Number(p.priceMax)) {
      hallFilterError.value = '最低价格不能大于最高价格'
      return
    }
    Object.assign(hallPreferences, p)
    appliedHallPreferences.value = p
    saveHallPreferences(p, context.authStore.user?.id)
    hallPage.value = 1
    context.hallDigestBaseline = null
    await context.fetchOrders()
  }
  async function setHallPage(page) {
    if (context.ordersStore.loading || page < 1) return
    hallPage.value = page
    context.hallDigestBaseline = null
    await context.fetchOrders()
  }
  function saveHallSoundPreferences() {
    saveHallPreferences({ ...appliedHallPreferences.value, soundMinimum: hallPreferences.soundMinimum,
      soundGameIds: hallPreferences.soundGameIds }, context.authStore.user?.id)
  }
  function toggleHallSoundGame(gameId) {
    const id = Number(gameId)
    hallPreferences.soundGameIds = hallPreferences.soundGameIds.includes(id)
      ? hallPreferences.soundGameIds.filter((value) => value !== id) : [...hallPreferences.soundGameIds, id]
    saveHallSoundPreferences()
  }
  onMounted(async () => {
    try {
      const response = await api.get('/games/', { params: { page_size: 100 } })
      hallGames.value = response.data.items || []
    } catch { /* Category and price filters remain usable if the game catalog is unavailable. */ }
  })
  return { hallPreferences, appliedHallPreferences, hallPage, hallFilterError, hallGames, hallRequestOptions, hallCategories: GAME_CATEGORIES,
    applyHallPreferences, setHallPage, saveHallSoundPreferences, toggleHallSoundGame }
}
