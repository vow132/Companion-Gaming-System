import { computed, ref } from 'vue'

/** Publisher blacklist confirmation for an order or individual claim. */
export function useOrderBlacklist(context) {
  const { blacklistStore } = context

  // ── 接单名单快捷拉黑（发单人/管理员）──
  // 复用 blacklist store 与 BlacklistConfirmModal，与「我的派单」列表的快捷拉黑
  // 保持同一套二次确认文案与提交逻辑。
  const showBlacklistConfirm = ref(false)

  const blacklistTarget = ref(null)

  // 订单概要「打手」卡片上的快捷拉黑：只给发单人（不是管理员代操作），
  // 目标固定为该单的 booster；多名额的其余打手仍走下方接单名单逐条操作。
  const canBlacklistOrderBooster = computed(() => (
    context.isOwner.value
    && context.order.value?.booster_id != null
    && Number(context.order.value.booster_id) !== Number(context.currentUser.value?.id)
  ))

  function openBlacklistConfirm(claim) {
    if (!claim?.booster_id || blacklistStore.isBlocked(claim.booster_id)) return
    blacklistTarget.value = {
      userId: Number(claim.booster_id),
      username: context.claimBoosterName(claim),
    }
    showBlacklistConfirm.value = true
  }

  function openBlacklistConfirmForOrderBooster() {
    const booster = context.order.value?.booster
    if (!booster || context.order.value?.booster_id == null) return
    openBlacklistConfirm({
      booster_id: context.order.value.booster_id,
      booster_nickname: booster.username,
    })
  }

  function onBlacklistBlocked(userId) {
    context.successMessage.value = `已拉黑该打手（用户 #${userId}）；对方仍能看到订单，但不能接单。`
  }

  return {
    showBlacklistConfirm,
    blacklistTarget,
    canBlacklistOrderBooster,
    openBlacklistConfirm,
    openBlacklistConfirmForOrderBooster,
    onBlacklistBlocked
  }
}
