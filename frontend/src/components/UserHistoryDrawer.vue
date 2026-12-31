<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElDrawer, ElIcon, ElInput, ElMessage } from 'element-plus'
import { Check, Close, EditPen } from '@element-plus/icons-vue'
import { errorMessage } from '../api'
import { reviewProfileRequest, userProfileHistory } from '../api/rbac'
import type { ProfileChangeRequest, UserSummary } from '../types/rbac'
import { displayLabel, formatPhone } from '../utils/user'
import UserAvatar from './UserAvatar.vue'

const props = defineProps<{
  user: UserSummary
  canManage: boolean
  maskPhone: boolean
}>()
const emit = defineEmits<{
  close: []
  updated: []
  editProfile: [user: UserSummary]
}>()

const records = ref<ProfileChangeRequest[]>([])
const loading = ref(false)
const loadError = ref('')
const reviewing = ref(false)
const rejecting = ref(false)
const rejectNote = ref('')
let controller: AbortController | null = null

const pendingRecord = computed(() => records.value.find(item => item.status === 'pending') ?? null)
const historyRecords = computed(() => records.value.filter(item => item.status !== 'pending'))

/** 加载当前用户的完整资料变更记录，切换用户时自动取消旧请求。 */
async function load() {
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  loadError.value = ''
  rejecting.value = false
  rejectNote.value = ''
  try {
    records.value = await userProfileHistory(props.user.id, controller.signal)
  } catch (cause) {
    if ((cause as { name?: string })?.name === 'CanceledError') return
    loadError.value = errorMessage(cause)
  } finally {
    loading.value = false
  }
}

watch(() => props.user.id, () => { void load() }, { immediate: true })
watch(() => [props.user.display_name, props.user.phone, props.user.has_pending_request], () => {
  void load()
})

/** 格式化变更与审核时间。 */
function formatTime(value: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  })
}

/** 审核通过或驳回该用户的待审资料申请。 */
async function submitReview(approved: boolean) {
  if (!pendingRecord.value || reviewing.value) return
  reviewing.value = true
  try {
    await reviewProfileRequest(pendingRecord.value.id, approved, approved ? null : (rejectNote.value.trim() || null))
    ElMessage.success(approved ? '已通过该用户的资料修改申请' : '已驳回该用户的资料修改申请')
    rejecting.value = false
    rejectNote.value = ''
    await load()
    emit('updated')
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    reviewing.value = false
  }
}

function statusLabel(item: ProfileChangeRequest) {
  if (item.change_source === 'admin_edit') return '管理员直改'
  if (item.status === 'pending') return '待审核'
  if (item.status === 'approved') return '审核通过'
  if (item.status === 'rejected') return '已驳回'
  return '已取消'
}

function statusTone(item: ProfileChangeRequest) {
  if (item.change_source === 'admin_edit') return 'accent'
  if (item.status === 'pending') return 'warn'
  if (item.status === 'approved') return 'green'
  if (item.status === 'rejected') return 'danger'
  return 'neutral'
}
</script>

<template>
  <ElDrawer :model-value="true" title="用户资料与变更历史" size="min(500px, 94vw)" class="user-history-drawer"
    :close-on-click-modal="!reviewing" @close="emit('close')">
    <div class="drawer-body">
      <!-- 用户基础资料卡 -->
      <section class="summary-card">
        <div class="summary-head">
          <UserAvatar :user-id="user.id" :avatar-key="user.avatar_key" :name="user.display_name"
            :username="user.username" :size="52" />
          <div class="summary-meta">
            <div class="summary-title">
              <strong>{{ displayLabel(user) }}</strong>
              <span :class="['tag', user.is_admin ? 'accent' : 'neutral']">
                {{ !user.is_admin ? '普通用户' : user.username === 'root' ? '超级管理员' : '管理员' }}
              </span>
            </div>
            <div class="sub-line">@{{ user.username }} · 手机号：{{ formatPhone(user.phone, maskPhone) }}</div>
          </div>
          <ElButton v-if="canManage" size="small" :icon="EditPen" @click="emit('editProfile', user)">编辑</ElButton>
        </div>
        <div v-if="user.role_names.length" class="role-row">
          <span v-for="name in user.role_names" :key="name" class="tag outline">{{ name }}</span>
        </div>
      </section>

      <!-- 当前待审核申请卡片 -->
      <section v-if="pendingRecord" class="pending-card" aria-label="待审核资料申请">
        <div class="pending-head">
          <span class="tag warn">待审核申请</span>
          <span class="sub-line tabular">{{ formatTime(pendingRecord.created_at) }}</span>
        </div>
        <dl class="diff-list">
          <div>
            <dt>用户姓名</dt>
            <dd>
              <span class="old-val">{{ pendingRecord.previous_display_name || '未填写' }}</span>
              <span class="arrow">→</span>
              <strong :class="{ changed: pendingRecord.previous_display_name !== pendingRecord.requested_display_name }">
                {{ pendingRecord.requested_display_name || '（清空）' }}
              </strong>
            </dd>
          </div>
          <div>
            <dt>手机号</dt>
            <dd class="tabular">
              <span class="old-val">{{ formatPhone(pendingRecord.previous_phone, maskPhone) }}</span>
              <span class="arrow">→</span>
              <strong :class="{ changed: pendingRecord.previous_phone !== pendingRecord.requested_phone }">
                {{ pendingRecord.requested_phone ? formatPhone(pendingRecord.requested_phone, maskPhone) : '（清空）' }}
              </strong>
            </dd>
          </div>
        </dl>

        <template v-if="canManage">
          <div v-if="!rejecting" class="review-actions">
            <ElButton type="primary" size="small" :loading="reviewing" @click="submitReview(true)">
              <ElIcon><Check /></ElIcon><span>通过审核</span>
            </ElButton>
            <ElButton type="danger" plain size="small" :disabled="reviewing" @click="rejecting = true">
              <ElIcon><Close /></ElIcon><span>驳回</span>
            </ElButton>
          </div>
          <div v-else class="reject-box">
            <ElInput v-model="rejectNote" type="textarea" :rows="2" maxlength="256"
              placeholder="选填驳回原因（将展示给申请人）" aria-label="驳回原因" />
            <div class="review-actions">
              <ElButton size="small" :disabled="reviewing" @click="rejecting = false">取消</ElButton>
              <ElButton type="danger" size="small" :loading="reviewing" @click="submitReview(false)">确认驳回</ElButton>
            </div>
          </div>
        </template>
      </section>

      <!-- 历史变更时间线 -->
      <section class="history-section">
        <div class="section-head">
          <h3>历史资料变更记录</h3>
          <span class="sub-line tabular">{{ historyRecords.length }} 条</span>
        </div>

        <p v-if="loading" class="empty-note">正在加载变更记录…</p>
        <p v-else-if="loadError" class="empty-note" role="alert">
          {{ loadError }} <ElButton link type="primary" @click="load">重试</ElButton>
        </p>
        <p v-else-if="!historyRecords.length" class="empty-note">
          {{ pendingRecord ? '暂无已处理的历史变更记录。' : '该用户尚无姓名或手机号变更记录。' }}
        </p>

        <ol v-else class="history-list">
          <li v-for="item in historyRecords" :key="item.id" class="history-item">
            <div class="item-head">
              <div class="item-tags">
                <span :class="['tag', statusTone(item)]">{{ statusLabel(item) }}</span>
                <span v-if="item.change_source === 'self_request'" class="sub-line">用户提交</span>
              </div>
              <span class="sub-line tabular">{{ formatTime(item.reviewed_at || item.created_at) }}</span>
            </div>
            <div class="item-diffs">
              <div class="diff-line">
                <span class="diff-label">姓名</span>
                <span class="old-val">{{ item.previous_display_name || '未填写' }}</span>
                <span class="arrow">→</span>
                <strong :class="{ changed: item.previous_display_name !== item.requested_display_name }">
                  {{ item.requested_display_name || '（清空）' }}
                </strong>
              </div>
              <div class="diff-line tabular">
                <span class="diff-label">手机</span>
                <span class="old-val">{{ formatPhone(item.previous_phone, maskPhone) }}</span>
                <span class="arrow">→</span>
                <strong :class="{ changed: item.previous_phone !== item.requested_phone }">
                  {{ item.requested_phone ? formatPhone(item.requested_phone, maskPhone) : '（清空）' }}
                </strong>
              </div>
            </div>
            <div v-if="item.reviewed_by_name || item.review_note" class="item-foot">
              <span v-if="item.reviewed_by_name">操作人：{{ item.reviewed_by_name }}</span>
              <span v-if="item.review_note">备注：{{ item.review_note }}</span>
            </div>
          </li>
        </ol>
      </section>
    </div>
  </ElDrawer>
</template>

<style scoped>
.drawer-body { display: flex; flex-direction: column; gap: 18px; }
.summary-card {
  padding: 16px; border-radius: 6px; background: var(--paper); border: 1px solid var(--line);
}
.summary-head { display: flex; align-items: center; gap: 14px; }
.summary-meta { min-width: 0; flex: 1; }
.summary-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.summary-title strong { font-size: 16px; color: var(--ink); }
.role-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--line); }
.pending-card {
  padding: 16px; border-radius: 6px; background: var(--amber-tint); border: 1px solid #ead1ac;
}
.pending-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; }
.diff-list { margin: 0; display: flex; flex-direction: column; gap: 8px; }
.diff-list > div { display: flex; align-items: baseline; gap: 10px; font-size: 13px; }
.diff-list dt { width: 58px; color: var(--muted); flex: none; }
.diff-list dd { margin: 0; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.review-actions { display: flex; align-items: center; gap: 8px; margin-top: 14px; }
.review-actions .el-button { gap: 4px; }
.reject-box { margin-top: 12px; }
.history-section { display: flex; flex-direction: column; gap: 12px; }
.section-head { display: flex; align-items: center; justify-content: space-between; }
.section-head h3 { margin: 0; font-size: 15px; font-weight: 600; color: var(--ink); }
.empty-note { text-align: center; padding: 26px 12px; font-size: 13px; color: var(--muted); background: var(--paper); border-radius: 6px; }
.history-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
.history-item {
  padding: 13px 14px; border-radius: 6px; background: var(--surface); border: 1px solid var(--line);
}
.item-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 10px; }
.item-tags { display: flex; align-items: center; gap: 8px; }
.item-diffs { display: flex; flex-direction: column; gap: 6px; font-size: 13px; }
.diff-line { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.diff-label { color: var(--muted); font-size: 12px; width: 32px; flex: none; }
.old-val { color: var(--muted); }
.arrow { color: #a19a8d; }
strong.changed { color: var(--accent); }
.item-foot {
  margin-top: 10px; padding-top: 8px; border-top: 1px dashed var(--line);
  display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 12px; color: var(--muted);
}
.sub-line { font-size: 12px; color: var(--muted); }
.tabular { font-variant-numeric: tabular-nums; }
.tag { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 12px; white-space: nowrap; }
.tag.accent { background: var(--tint); color: var(--accent); }
.tag.neutral { background: var(--wash); color: var(--muted); }
.tag.outline { background: var(--surface); border: 1px solid var(--line); color: #49473f; }
.tag.warn { background: #fff7eb; color: var(--amber); border: 1px solid #e6c696; font-weight: 500; }
.tag.green { background: var(--green-tint); color: var(--green); }
.tag.danger { background: #fbecee; color: #b63644; }
</style>
