<script>
import { inject } from 'vue'
import { Wallet } from 'lucide-vue-next'
import SignedImage from '@/components/SignedImage.vue'
export default { name: 'AdminWithdrawalsPanel', components: { SignedImage, Wallet }, setup() { return inject('admin-panel-context') } }
</script>

<template>
<section  class="surface-card p-6 sm:p-8">
      <div class="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <h2 class="text-2xl font-semibold text-ink-1">提现处理</h2>
        <div class="flex gap-3">
          <select v-model="withdrawalStatus" class="input min-w-[160px]" @change="fetchWithdrawals(1)">
            <option v-for="option in WITHDRAWAL_STATUS_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </div>
      </div>

      <!-- 提现分类胶囊：银行卡分类保留（可正常审核 / 标记已打款），只是不参与批量打款 -->
      <div class="mt-4 flex flex-wrap items-center gap-2">
        <button
          v-for="channel in withdrawalChannelPills"
          :key="channel.value"
          type="button"
          :class="withdrawalChannel === channel.value ? 'tab-pill-active' : 'tab-pill'"
          @click="changeWithdrawalChannel(channel.value)"
        >
          {{ channel.label }}
        </button>

        <!-- 本页全选：一键勾选/反选当前页所有可勾选的提现（翻页会换一组，不影响其它页的勾选） -->
        <label
          v-if="walletStore.adminWithdrawals.length"
          class="ml-auto inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-sm text-ink-2"
          title="勾选本页所有待审核/待打款的提现"
          @click.stop
        >
          <input
            type="checkbox"
            class="cursor-pointer"
            :checked="allPageSelected"
            :disabled="!pageSelectableWithdrawals.length"
            @click.stop
            @change="togglePageSelection"
          />
          全选本页
        </label>
      </div>

      <!-- 勾选提现单 → 打包成打款批次；没有勾选但当前筛选命中可勾选单时，仍展示全选入口 -->
      <div v-if="selectedWithdrawalIds.length || (selectablePreview && selectablePreview.count)" class="mt-4 flex flex-wrap items-center gap-3">
        <span v-if="selectedWithdrawalIds.length" class="text-sm text-ink-2">已选 {{ selectedWithdrawalIds.length }} 笔 · 合计 {{ formatPrice(selectedWithdrawalTotal) }}</span>
        <span v-if="withdrawalChannel === 'BANK' && selectedWithdrawalIds.length" class="message-info !py-1.5">银行卡不参与批量打款</span>
        <!-- 全选当前筛选：一次勾选当前筛选命中的全部提现，不必逐页点 -->
        <button
          v-if="selectablePreview && selectablePreview.count && !selectablePreview.exceeded"
          type="button"
          class="btn-secondary min-h-[44px] !px-4 !py-2"
          :title="`勾选当前筛选下的 ${selectablePreview.count} 笔提现`"
          @click="selectAllMatchingFilter"
        >
          全选当前筛选
          <span class="text-xs text-ink-3">（{{ selectablePreview.count }} 笔 · {{ formatPrice(selectablePreview.total_amount) }}）</span>
        </button>
        <button
          v-else-if="selectablePreview && selectablePreview.exceeded"
          type="button"
          class="btn-secondary min-h-[44px] !px-4 !py-2"
          disabled
          title="当前筛选命中的提现超过单个批次上限，请先缩小筛选范围再分批创建"
        >
          超过 3000 笔，请先缩小筛选范围分批创建
        </button>
        <button
          v-if="selectedWithdrawalIds.length"
          type="button"
          class="btn-primary min-h-[44px] !px-4 !py-2"
          :disabled="withdrawalChannel === 'BANK'"
          :title="withdrawalChannel === 'BANK' ? '银行卡不参与批量打款' : ''"
          @click="openPayoutBatchModal"
        >
          创建打款批次
        </button>
        <button v-if="selectedWithdrawalIds.length" type="button" class="btn-ghost !px-4 !py-2" @click="clearWithdrawalSelection">取消选择</button>
      </div>

      <div v-if="loadingWithdrawals" class="mt-6 space-y-3" aria-busy="true">
        <div v-for="n in 4" :key="`wd-skeleton-${n}`" class="skeleton h-36 !rounded-card"></div>
      </div>

      <div v-else-if="!walletStore.adminWithdrawals.length" class="empty-state mt-6">
        <div class="empty-state__icon" aria-hidden="true"><Wallet :size="22" class="text-ink-3" /></div>
        <h3 class="empty-state__title">暂无提现申请</h3>
        <p class="empty-state__copy">用户提交提现后，会按状态出现在这里。</p>
      </div>

      <div v-else class="mt-6 space-y-3">
        <article
          v-for="item in walletStore.adminWithdrawals"
          :key="item.id"
          class="catalog-card cyber-corner cursor-pointer transition-colors duration-base hover:border-primary"
          @click="openWithdrawalDetail(item)"
        >
          <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="min-w-0 max-w-full space-y-2">
              <div class="flex flex-wrap items-center gap-2">
                <h3 class="text-xl font-semibold text-ink-1">#{{ item.id }} {{ withdrawalApplicant(item) }}</h3>
                <span :class="['tag', getWithdrawalStatusTagClass(item.status)]">{{ item.in_transit_at && ['PENDING', 'APPROVED'].includes(item.status) ? '渠道代付在途' : getWithdrawalStatusLabel(item.status) }}</span>
              </div>
              <p class="text-sm text-ink-2">
                {{ getChannelLabel(item.channel) }} · {{ item.account_name || '-' }} · {{ item.account_no || '-' }}
              </p>
              <p class="text-xs text-ink-3">申请于 {{ formatDateTime(item.created_at) }}</p>
              <p v-if="item.paid_at" class="text-xs text-ink-3">打款于 {{ formatDateTime(item.paid_at) }}</p>
            </div>

            <div class="flex shrink-0 flex-col items-end gap-3">
              <p class="text-2xl font-semibold tabular-nums text-price">{{ formatPrice(item.amount) }}</p>
              <p v-if="Number(item.fee_amount) > 0" class="text-xs tabular-nums text-ink-2">
                手续费 {{ formatPrice(item.fee_amount) }}（{{ Number(item.fee_rate) }}%）· 实际打款 {{ formatPrice(item.net_amount) }}
              </p>
              <!-- 收款二维码缩略图（点击在弹窗内放大） -->
              <SignedImage
                v-if="item.qrcode_url"
                :raw-url="item.qrcode_url"
                alt="收款二维码"
                class="h-14 w-14 rounded-tile border border-line-1 object-cover"
                loading="lazy"
              />
              <span v-else class="text-xs text-ink-3">未上传二维码</span>
            </div>
          </div>

          <div
            v-if="item.status === 'REJECTED' && item.reject_reason"
            class="message-error mt-4"
          >
            驳回原因：{{ item.reject_reason }}
          </div>

          <div
            v-if="item.payment_reference"
            class="message-info mt-4"
          >
            打款流水号：{{ item.payment_reference }}
          </div>

          <div class="mt-4 flex flex-wrap items-center justify-between gap-3">
            <!-- 勾选加入打款批次：点击不能顺带打开详情弹窗（@click.stop 拦住冒泡） -->
            <label
              v-if="canSelectWithdrawal(item)"
              class="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-sm text-ink-2"
              title="仅待审核/待打款的提现可加入批次"
              @click.stop
            >
              <input
                type="checkbox"
                class="cursor-pointer"
                :checked="isWithdrawalSelected(item.id)"
                title="仅待审核/待打款的提现可加入批次"
                @click.stop
                @change="toggleWithdrawalSelection(item)"
              />
              加入批次
            </label>
            <span v-else class="text-xs text-ink-3" title="仅待审核/待打款的提现可加入批次">不可加入批次</span>
            <p class="text-xs text-ink-3">点击卡片查看详情并处理 →</p>
          </div>
        </article>
      </div>

      <div v-if="walletStore.adminWithdrawalsPagination.pages > 1" class="mt-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <p class="text-sm text-ink-2">
          {{ walletStore.adminWithdrawalsPagination.page }} / {{ walletStore.adminWithdrawalsPagination.pages }}
        </p>
        <div class="flex items-center gap-2">
          <button
            class="btn-secondary !px-4 !py-2"
            :disabled="walletStore.adminWithdrawalsPagination.page <= 1"
            @click="fetchWithdrawals(walletStore.adminWithdrawalsPagination.page - 1)"
          >
            上一页
          </button>
          <button
            class="btn-secondary !px-4 !py-2"
            :disabled="walletStore.adminWithdrawalsPagination.page >= walletStore.adminWithdrawalsPagination.pages"
            @click="fetchWithdrawals(walletStore.adminWithdrawalsPagination.page + 1)"
          >
            下一页
          </button>
        </div>
      </div>
    </section>
</template>
