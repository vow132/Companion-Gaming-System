import { computed, ref } from 'vue'

/** Conversation resolution, floating chat and platform contact. */
export function useOrderCommunication(context) {
  const { chatStore, router } = context

  const chatLoading = ref(false)

  // 悬浮聊天窗：点击订单上的聊天入口后不跳路由，直接在当前订单页浮层对话。
  const chatFloatingOpen = ref(false)

  const chatFloatingConversationId = ref(null)

  // 会话失败就近提示：终态订单后端仍拒绝「新建」会话（403），
  // 顶部 errorMessage 离按钮太远，用户只看到按钮闪一下"打开中..."，故在按钮下方同步展示。
  const chatError = ref('')

  const chatTargetUserId = computed(() => {
    if (!context.order.value || !context.currentUser.value) {
      return null
    }
    if (context.isOwner.value) {
      return context.order.value.booster_id || context.order.value.designated_booster_id || null
    }
    if (context.isAssignedBooster.value) {
      return context.order.value.user_id || null
    }
    // 已报名但不是首抢打手时，历史订单仍可联系发布者
    if (context.myClaim.value && context.isBooster.value && !context.isOwner.value) {
      return context.order.value.user_id || null
    }
    // 代练在 PENDING 状态下也可以和老板聊（接单前沟通）
    if (context.isBooster.value && !context.isOwner.value && context.canAcceptOrder.value) {
      return context.order.value.user_id || null
    }
    return null
  })

  // 当前订单 + 当前对方在本地的会话（用于悬浮入口的未读角标；没有则显示 0）。
  const orderChatConversation = computed(() => {
    const orderId = Number(context.order.value?.id)
    const targetId = Number(chatTargetUserId.value)
    if (!Number.isFinite(orderId) || !Number.isFinite(targetId)) {
      return null
    }
    return chatStore.conversations.find((item) => {
      if (Number(item.order_id) !== orderId) return false
      if (Number(item.counterpart_user_id) === targetId) return true
      return (item.participants || []).some(
        (participant) => Number(participant.user_id ?? participant.user?.id) === targetId,
      )
    }) || null
  })

  // 非发布人没有接单权限时，仍允许打开已有的历史会话（can_accept=false 不能
  // 封死售后记录），但不给「新建订单咨询」入口，避免点了必 403。
  const canStartChat = computed(() => {
    if (chatTargetUserId.value == null) {
      return false
    }
    if (context.isOwner.value || context.canAccept.value) {
      return true
    }
    return Boolean(orderChatConversation.value)
  })

  const orderChatUnread = computed(() => Math.max(0, Number(orderChatConversation.value?.unread_count || 0)))

  // 建联失败文案：优先使用后端可读 detail（409 已包含可操作提示），
  // 没有 detail 时按状态码给出下一步动作，避免只显示“请求失败”。
  function resolveChatFailureText(result) {
    if (result?.error) {
      return result.error
    }
    if (result?.status === 409) {
      return '该订单已有其他对话，请到消息中心查看你参与的会话，或联系客服协助处理'
    }
    if (result?.code === 'chat_rate_limited' || result?.status === 429) {
      return '操作过于频繁，请稍后再试'
    }
    if (result?.status === 403) {
      return '当前无法联系对方，请到消息中心查看已有会话或联系客服协助'
    }
    return '打开会话失败，请稍后重试'
  }

  async function handleStartConversation(boosterId) {
    const target = typeof boosterId === 'number' ? boosterId : chatTargetUserId.value
    // 重入 guard：请求在飞时忽略连点，避免重复创建会话
    if (!target || chatLoading.value) {
      return
    }

    chatLoading.value = true
    context.errorMessage.value = ''
    chatError.value = ''
    context.successMessage.value = ''
    const requestedOrderId = context.order.value?.id
    const requestedTargetId = target
    try {
      const result = await chatStore.startConversation(requestedTargetId, requestedOrderId)
      if (result.success && result.data) {
        // 订单可能已在请求期间切换：不要把旧订单会话的浮窗开到新订单上。
        if (Number(context.order.value?.id) !== Number(requestedOrderId)) {
          return
        }
        // 订单会话改为在当前页打开悬浮窗，保留订单上下文；需要全屏时点浮窗
        // 头部的“展开”按钮进入消息中心。
        chatFloatingConversationId.value = result.data.id
        chatFloatingOpen.value = true
      } else if (result.success) {
        // stale：会话其实已在服务端创建成功，只是本地会话上下文已切换
        context.successMessage.value = '会话已创建，请到消息中心查看'
      } else {
        const failureText = resolveChatFailureText(result)
        context.errorMessage.value = failureText
        chatError.value = failureText
      }
    } catch (err) {
      const failureText = resolveChatFailureText({
        error: err?.message,
        status: err?.status,
        code: err?.code,
      })
      context.errorMessage.value = failureText
      chatError.value = failureText
    } finally {
      // 任何路径都要复位，否则按钮永久停在"打开中..."
      chatLoading.value = false
    }
  }

  // 悬浮聊天窗关闭：卸载 ChatPanel 会清空 activeConversationId，之后的新消息
  // 会重新进入未读；不把浮窗改成 v-show 隐藏，避免“看起来关了但其实仍在读”。
  function closeChatFloating() {
    chatFloatingOpen.value = false
  }

  // 展开到完整的消息中心详情页；关闭浮窗后再跳，避免两个 ChatPanel 同时挂载。
  function expandChatFloating() {
    const conversationId = chatFloatingConversationId.value
    chatFloatingOpen.value = false
    if (conversationId != null) {
      router.push({ name: 'chat-detail', params: { id: conversationId } })
    }
  }

  // 联系管理员：原 /support AI 客服页已下线，改为直达管理员会话；
  // presetMessage 供售后兜底预填案情。loading/错误处理结构照抄 handleStartConversation。
  async function handleContactAdmin(options = {}) {
    // 重入 guard：请求在飞时忽略连点，避免重复创建会话
    if (chatLoading.value) {
      return
    }

    chatLoading.value = true
    context.errorMessage.value = ''
    chatError.value = ''
    context.successMessage.value = ''
    try {
      const result = await chatStore.startAdminConversation({
        presetMessage: options.presetMessage || '',
      })
      if (result.success && result.data) {
        router.push({ name: 'chat-detail', params: { id: result.data.id } })
      } else if (result.success) {
        // stale：会话其实已在服务端创建成功，只是本地会话上下文已切换
        context.successMessage.value = '会话已创建，请到消息中心查看'
      } else {
        const failureText = resolveChatFailureText(result)
        context.errorMessage.value = failureText
        chatError.value = failureText
      }
    } catch (err) {
      const failureText = resolveChatFailureText({
        error: err?.message,
        status: err?.status,
        code: err?.code,
      })
      context.errorMessage.value = failureText
      chatError.value = failureText
    } finally {
      // 任何路径都要复位，否则按钮永久停在"打开中..."
      chatLoading.value = false
    }
  }

  return {
    chatLoading,
    chatFloatingOpen,
    chatFloatingConversationId,
    chatError,
    chatTargetUserId,
    orderChatConversation,
    canStartChat,
    orderChatUnread,
    resolveChatFailureText,
    handleStartConversation,
    closeChatFloating,
    expandChatFloating,
    handleContactAdmin
  }
}
